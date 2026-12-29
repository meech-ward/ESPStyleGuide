// The adapter is a separate translation unit. These calls stand in for the
// ESP-IDF transport after the frame headers are parsed. All waits use virtual time.
#include "outbound.hpp"
#include <bench_wifi.h>
#include <esp_timer.h>
#include <esp_transport_ws.h>

#include <cassert>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <initializer_list>
#include <string_view>

namespace {
using namespace std::string_view_literals;
using Op = ws_transport_opcodes_t;
constexpr auto text = WS_TRANSPORT_OPCODES_TEXT;
constexpr auto cont = WS_TRANSPORT_OPCODES_CONT;
constexpr auto ping = WS_TRANSPORT_OPCODES_PING;
constexpr auto pong = WS_TRANSPORT_OPCODES_PONG;
constexpr auto close_frame = WS_TRANSPORT_OPCODES_CLOSE;

struct Read {
    Op code;
    std::string_view bytes;
    bool final = true;
    int total = -1;           // override on split payloads
    bool wifi_loss = false;
    int ready_ms{};
};

struct Write {
    Op code;
    std::string_view bytes;
    int result;
};

// Insert a station event after the adapter's last check and immediately
// before the application takes ownership or commits a parsed command.
enum class Change { none, connect_loss, connect_cycle, pause, cycle, loss, repeat, read_cycle };
enum class Setup { tcp, ws, configure, connect, upgrade, upgrade_cycle, open };
struct Attempt {
    Setup setup;
    int retry_ms;
    std::initializer_list<Read> reads{};
    std::initializer_list<Write> writes{};
    std::string_view message{};
    bool silent_tail{};
    Change change{};
};

// End each input with a TCP read error unless an earlier check already stops it.
const Attempt attempts[]{
    {Setup::tcp, 250},
    {Setup::ws, 500},
    {Setup::configure, 1000},
    {Setup::connect, 2000},
    {Setup::upgrade, 4000},
    {Setup::open, 4000, {{text, "discard", false}}},
    {Setup::open, 250,
     {{text, "fi", false, 5}, {text, "rst", false, 5}, {ping, "ok"}, {cont, "second"},
      {close_frame, "bye"}},
     {{pong, "ok", 2}, {text, "reply", 5}, {close_frame, "bye", 3}}, "firstsecond"},
    {Setup::open, 500, {{text, "old", true, -1, true}}},
    {Setup::open, 1000, {{text, "a", true, 129}}},
    {Setup::open, 2000, {{text, "a", true, 2}, {text, "", true, 2}}},
    {Setup::open, 4000, {{text, "short"}}, {{text, "reply", 2}}, "short"},
    {Setup::open, 4000, {{text, "rejected"}}, {{text, "reply", -1}}, "rejected"},
    {Setup::open, 250, {{text, "recovered"}}, {{text, "reply", 5}}, "recovered"},
    {Setup::open, 500,
     {{pong, "ok", true, -1, false, 3100}, {pong, "wrong", true, -1, false, 6500}},
     {{ping, "ok", 2}, {ping, "ok", 2}}, {}, true},
    {Setup::open, 1000, {{text, "half", false}}, {}, {}, true},
    {Setup::open, 2000, {{ping, ""}, {close_frame, ""}}, {{pong, "", 0}, {close_frame, "", 0}}},
    {Setup::open, 4000, {}, {}, {}, false, Change::connect_loss},
    {Setup::open, 4000, {}, {}, {}, false, Change::connect_cycle},
    {Setup::open, 4000, {{text, "pause"}}, {}, "pause", false, Change::pause},
    {Setup::open, 4000, {{text, "cycle"}}, {}, "cycle", false, Change::cycle},
    {Setup::open, 4000, {{text, "loss"}}, {}, "loss", false, Change::loss},
    {Setup::open, 250, {{text, "repeat"}}, {{text, "reply", 5}}, "repeat", false, Change::repeat},
    {Setup::upgrade_cycle, 500},
    {Setup::open, 1000, {{text, "old"}}, {}, {}, false, Change::read_cycle},
    {Setup::open, 250, {{text, "fresh"}}, {{text, "reply", 5}}, "fresh"},
};
int tcp, ws;
bool have_tcp{}, have_ws{}, connected{}, delivered{}, claimed{}, committed{};
unsigned session{}, ended{};
std::size_t current_attempt{}, read_index{}, write_index{};
std::int64_t began{}, stopped{}, pauses{};
const Attempt& current() { return attempts[current_attempt]; }

constexpr unsigned source = 0x0100007f;
void cycle() {
    station.select(0x0200007f);
    station.select(source);
}
}  // namespace

int* esp_transport_tcp_init() {
    assert(!selecting && !have_tcp && !have_ws && !connected && !pauses);
    have_tcp = current().setup != Setup::tcp;
    return have_tcp ? &tcp : nullptr;
}

int* esp_transport_ws_init(int* parent) {
    assert(parent == &tcp && have_tcp);
    have_ws = current().setup != Setup::ws;
    return have_ws ? &ws : nullptr;
}

int esp_transport_ws_set_config(int* transport, const esp_transport_ws_config_t* config) {
    assert(transport == &ws && have_ws && config->ws_path == "/bench"sv && config->propagate_control_frames);
    return current().setup == Setup::configure ? -1 : 0;
}

int esp_transport_connect(int*, const char* host, int port, int timeout) {
    assert(host == "127.0.0.1"sv && port == 8123 && timeout == 2000);
    return current().setup == Setup::connect ? -1 : 0;
}

int esp_transport_ws_get_upgrade_request_status(int*) {
    if (current().setup == Setup::upgrade_cycle) {
        cycle();
    }
    return current().setup == Setup::upgrade ? 503 : 101;
}

int esp_transport_poll_read(int*, int timeout) {
    assert(connected && timeout > 0 && clock_ms - began < 15000);
    const auto& step = current();
    if (read_index < step.reads.size() ? step.reads.begin()[read_index].ready_ms > clock_ms - began
                                      : step.silent_tail) {
        clock_ms += timeout;
        return 0;
    }
    return 1;
}

int esp_transport_read(int*, char* buffer, int size, int timeout) {
    assert(connected && size > 0 && timeout > 0);
    if (read_index == current().reads.size()) {
        return -1;
    }
    const auto& part = current().reads.begin()[read_index++];
    if (part.wifi_loss) {
        station.disconnected();
    } else if (current().change == Change::read_cycle) {
        cycle();
    }
    clock_ms += 5;
    assert(static_cast<int>(part.bytes.size()) <= size);
    std::memcpy(buffer, part.bytes.data(), part.bytes.size());
    return part.bytes.size();
}

Op esp_transport_ws_get_read_opcode(int*) { return current().reads.begin()[read_index - 1].code; }
bool esp_transport_ws_get_fin_flag(int*) { return current().reads.begin()[read_index - 1].final; }
int esp_transport_ws_get_read_payload_len(int*) {
    const auto& part = current().reads.begin()[read_index - 1];
    return part.total < 0 ? static_cast<int>(part.bytes.size()) : part.total;
}

int esp_transport_ws_send_raw(int*, Op code, const char* data, int size, int) {
    assert(connected && write_index < current().writes.size());
    const auto& expected = current().writes.begin()[write_index++];
    assert(code == (expected.code | WS_TRANSPORT_OPCODES_FIN));
    assert(expected.bytes == std::string_view(data, size));
    return expected.result;
}

int esp_transport_destroy(int* handle) {
    assert(!connected && have_tcp);
    if (handle == &ws) {
        assert(have_ws);
        have_ws = false;
    } else {
        assert(handle == &tcp && !have_ws);
        have_tcp = false;
    }
    return 0;
}

void vTaskDelay(unsigned ms) {
    assert(!have_tcp && !have_ws && !connected);
    if (selecting) {
        assert(ms == 200);
        selecting = false;
        return;
    }
    if (!pauses) {
        stopped = clock_ms;
    }
    pauses += ms;
    clock_ms += ms;
    assert(pauses <= current().retry_ms);
    if (pauses == current().retry_ms) {
        assert(clock_ms - stopped == current().retry_ms);
        assert(read_index == current().reads.size());
        assert(write_index == current().writes.size());
        assert(delivered == !current().message.empty());
        assert(ended == session);
        if (++current_attempt == std::size(attempts)) {
            assert(session == 19);
            std::puts("SocketClient transport checks passed. All 25 attempts settled.");
            std::exit(0);
        }
        read_index = write_index = 0;
        pauses = 0;
        delivered = claimed = committed = false;
    }
}

int main() {
    station.select(source);
    const auto before = station.generation();
    station.select(source);
    assert(station.generation() == before);
    cycle();
    assert(station.source() == source && station.generation() == before + 4);
    station.disconnected();
    assert(station.generation() == before + 6);
    assert(!outbound::current(0) && !outbound::current(1));

    outbound::run({
        .connected = [](unsigned id) {
            assert(!connected && current().setup == Setup::open && id == session + 1);
            ++session;
            connected = true;
            began = clock_ms;
            assert(outbound::current(id) && !outbound::current(id - 1));
            const auto change = current().change;
            if (change == Change::connect_loss) {
                station.disconnected();
            } else if (change == Change::connect_cycle) {
                cycle();
            }
            claimed = outbound::current(id);
            assert(claimed == (change != Change::connect_loss && change != Change::connect_cycle));
        },
        .message = [](unsigned id, std::string_view data, std::chrono::milliseconds arrival,
                      std::span<char> reply) -> std::size_t {
            assert(connected && id == session && !delivered && data == current().message);
            assert(arrival.count() == began);
            delivered = true;
            assert(claimed && outbound::current(id));
            switch (current().change) {
            case Change::pause:
                station.select(0);
                assert(!outbound::current(id));
                station.select(source);
                break;
            case Change::cycle: cycle(); break;
            case Change::loss: station.disconnected(); break;
            case Change::repeat: station.select(source); break;
            default: break;
            }
            if (!outbound::current(id)) {
                return 0;
            }
            committed = true;
            std::memcpy(reply.data(), "reply", 5);
            return 5;
        },
        .disconnected = [](unsigned id) {
            assert(connected && id == session && have_tcp && have_ws);
            assert(!outbound::current(id));
            // A failed reply after a valid commit still counts as a commit.
            assert(committed == (!current().message.empty() && current().writes.size() != 0));
            if (current().silent_tail) {
                const auto age = clock_ms - began;
                const int limit = current().writes.size() ? 9000 : 2000;
                assert(age >= limit && age <= limit + 800);
            }
            connected = false;
            ++ended;
        },
    });
}
