#include "outbound.hpp"
#include "assembly.hpp"
#include "bench_wifi.h"

#include <esp_err.h>
#include <esp_heap_caps.h>
#include <esp_timer.h>
#include <esp_transport_tcp.h>
#include <esp_transport_ws.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>
#include <lwip/inet.h>

#include <atomic>
#include <cstdio>
#include <memory>
#include <type_traits>

namespace outbound {
namespace {
using namespace std::chrono_literals;
using Op = ws_transport_opcodes_t;
constexpr int port = 8123;
constexpr int io_ms = 800;
static_assert(std::atomic_uint::is_always_lock_free);
std::atomic_uint active{};
std::atomic<std::uint32_t> generation{};

Time now() {
    return Time{esp_timer_get_time() / 1000};
}

struct Peer {
    std::uint32_t revision{bench_wifi_generation()};
    std::uint32_t ip{bench_wifi_source()};

    [[nodiscard]] bool current() const {
        return !(revision & 1u) && revision == bench_wifi_generation();
    }
};

struct Destroy {
    void operator()(esp_transport_handle_t handle) const { esp_transport_destroy(handle); }
};
using Transport = std::unique_ptr<std::remove_pointer_t<esp_transport_handle_t>, Destroy>;

// IDF 6.1.1 temporarily masks the payload in place, even with a const char*
// argument. Use writable storage. A short write leaves a truncated frame.
// Sending the suffix as a new frame would corrupt the stream.
bool send(esp_transport_handle_t ws, Op code, std::span<char> bytes) {
    const auto opcode = static_cast<Op>(code | WS_TRANSPORT_OPCODES_FIN);
    const auto size = static_cast<int>(bytes.size());
    return esp_transport_ws_send_raw(ws, opcode, bytes.data(), size, io_ms) == size;
}

struct Frame {
    Op opcode;
    bool final;
    std::span<char> bytes;
};

// Read one complete wire frame. Additional reads finish this payload using
// the same IDF handle. Reconnect on a stall or size error, before dispatch.
std::expected<Frame, const char*> receive(esp_transport_handle_t ws, std::span<char> buffer) {
    int used = esp_transport_read(ws, buffer.data(), buffer.size(), io_ms);
    if (used < 0) {
        return std::unexpected("read");
    }
    const auto opcode = esp_transport_ws_get_read_opcode(ws);
    const int size = esp_transport_ws_get_read_payload_len(ws);
    if (opcode == WS_TRANSPORT_OPCODES_NONE || (size > 0 && used == 0)) {
        return std::unexpected("stall");
    }
    if (size < used || static_cast<std::size_t>(size) > buffer.size()) {
        return std::unexpected("size");
    }
    const auto deadline = now() + 800ms;
    while (used < size) {
        const auto remaining = deadline - now();
        if (remaining <= 0ms) {
            return std::unexpected("stall");
        }
        const int n = esp_transport_read(ws, buffer.data() + used, size - used, remaining.count());
        if (n <= 0 || n > size - used) {
            return std::unexpected("stall");
        }
        used += n;
    }
    return Frame{opcode, esp_transport_ws_get_fin_flag(ws), buffer.first(size)};
}

const char* serve(esp_transport_handle_t ws, Peer peer, Handler handler,
                  unsigned session, Backoff& retry, unsigned& replies) {
    Assembly assembly;
    std::array<char, capacity> buffer{};
    std::array<char, capacity> reply{};
    auto idle = now() + 3s;
    std::optional<Time> pong_due;
    while (peer.current()) {
        if (assembly.expired(now())) {
            return "incomplete";
        }
        if (pong_due && now() >= *pong_due) {
            return "silence";
        }
        if (!pong_due && now() >= idle) {
            char ping[]{'o', 'k'};
            if (!send(ws, WS_TRANSPORT_OPCODES_PING, ping)) {
                return "ping";
            }
            pong_due = now() + 3s;
        }

        const int ready = esp_transport_poll_read(ws, 200);
        if (ready < 0) {
            return "poll";
        }
        if (ready == 0) {
            continue;
        }
        const auto arrival = now();
        auto frame = receive(ws, buffer);
        if (!frame) {
            return frame.error();
        }
        if (!peer.current()) {
            return "changed";
        }
        if (pong_due && now() >= *pong_due) {
            return "silence";
        }
        idle = now() + 3s;
        const std::string_view text{frame->bytes.data(), frame->bytes.size()};
        switch (frame->opcode) {
        case WS_TRANSPORT_OPCODES_PING:
            if (!send(ws, WS_TRANSPORT_OPCODES_PONG, frame->bytes)) {
                return "pong";
            }
            continue;
        case WS_TRANSPORT_OPCODES_PONG:
            if (text == "ok") {
                pong_due.reset();
            }
            continue;
        case WS_TRANSPORT_OPCODES_CLOSE:
            return send(ws, WS_TRANSPORT_OPCODES_CLOSE, frame->bytes) ? "close" : "close_write";
        case WS_TRANSPORT_OPCODES_CONT:
        case WS_TRANSPORT_OPCODES_TEXT:
            break;
        default:
            return "kind";
        }

        auto message = assembly.append(frame->opcode == WS_TRANSPORT_OPCODES_CONT,
                                       frame->final, text, arrival, now());
        if (!message) {
            return message.error();
        }
        if (!*message) {
            continue;
        }
        const auto& complete = **message;
        const auto size = handler.message(session, complete.text, complete.received, reply);
        if (size == 0 || size > reply.size()) {
            return "reply";
        }
        if (!peer.current() ||
            !send(ws, WS_TRANSPORT_OPCODES_TEXT, std::span{reply}.first(size))) {
            return "write";
        }
        ++replies;
        retry.exchanged();
    }
    return "changed";
}

const char* attempt(Peer peer, Handler handler, unsigned& session, Backoff& retry, unsigned& replies) {
    // Destroy WS before its borrowed TCP parent. Destroying TCP closes the
    // socket, including after a failed upgrade. No state crosses attempts.
    Transport tcp{esp_transport_tcp_init()};
    if (!tcp) {
        return "tcp_init";
    }
    Transport ws{esp_transport_ws_init(tcp.get())};
    esp_transport_ws_config_t config{};
    config.ws_path = "/bench";
    config.propagate_control_frames = true;
    if (!ws || esp_transport_ws_set_config(ws.get(), &config) != ESP_OK) {
        return "ws_init";
    }
    char host[INET_ADDRSTRLEN];
    if (!inet_ntop(AF_INET, &peer.ip, host, sizeof(host)) ||
        esp_transport_connect(ws.get(), host, port, 2000) != 0 ||
        esp_transport_ws_get_upgrade_request_status(ws.get()) != 101) {
        return "connect";
    }
    if (!peer.current()) {
        return "changed";
    }
    if (++session == 0) {
        ++session;
    }
    generation.store(peer.revision);
    active.store(session);
    handler.connected(session);
    std::printf("WS connected session=%u\n", session);
    const auto reason = serve(ws.get(), peer, handler, session, retry, replies);
    active.store(0);
    handler.disconnected(session);
    return reason;
}
}  // namespace

bool current(unsigned session) noexcept {
    // Bracket the generation check so a later connection cannot lend an
    // old ID its new network state. No lock, I/O or retry in a caller's lock.
    return session != 0 && active.load() == session &&
           generation.load() == bench_wifi_generation() && active.load() == session;
}

[[noreturn]] void run(Handler handler) {
    std::printf("WS ready port=%d capacity=%zu\n", port, capacity);
    Backoff retry;
    unsigned session{};
    unsigned tries{};
    for (;;) {
        const Peer peer;
        if (!peer.ip || !peer.current()) {
            vTaskDelay(pdMS_TO_TICKS(200));
            continue;
        }
        unsigned replies{};
        const auto reason = attempt(peer, handler, session, retry, replies);
        const auto delay = retry.take();
        constexpr auto caps = MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT;
        std::printf("WS end attempt=%u session=%u reason=%s replies=%u delay_ms=%u "
                    "heap=%zu minimum=%zu largest=%zu stack=%u\n",
                    ++tries, session, reason, replies, delay, heap_caps_get_free_size(caps),
                    heap_caps_get_minimum_free_size(caps), heap_caps_get_largest_free_block(caps),
                    static_cast<unsigned>(uxTaskGetStackHighWaterMark(nullptr)));
        for (unsigned elapsed = 0; elapsed < delay && peer.ip == bench_wifi_source(); elapsed += 50) {
            vTaskDelay(pdMS_TO_TICKS(50));
        }
    }
}
}  // namespace outbound
