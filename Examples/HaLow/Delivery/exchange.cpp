#include "exchange.hpp"
#include "delivery.hpp"
#include "store.hpp"
#include "radio.h"

#include <arpa/inet.h>
#include <fcntl.h>
#include <sys/poll.h>
#include <sys/socket.h>
#include <unistd.h>

#include <array>
#include <cerrno>
#include <chrono>
#include <cinttypes>
#include <cstdio>
#include <thread>

#ifndef TELEMETRY_PORT
#define TELEMETRY_PORT 42420
#endif

namespace telemetry {
namespace {
using namespace delivery;
using namespace std::chrono_literals;
using Clock = std::chrono::steady_clock;

#ifdef CONFIG_HALOW_AP_MODE
Ledger state;
constexpr auto incoming = Kind::data;
constexpr unsigned local_port = TELEMETRY_PORT;
constexpr unsigned peer_port = TELEMETRY_PORT + 1;
#else
Outbox state;
constexpr auto incoming = Kind::ack;
constexpr unsigned local_port = TELEMETRY_PORT + 1;
constexpr unsigned peer_port = TELEMETRY_PORT;

// A pausable source generates one more value when a slot becomes free.
bool generate(Outbox& box) {
    const auto id = box.first + box.used;
    return id <= 16 && offer(box, 7 * (id - 1));
}
#endif

// Single owner. If the save fails, stop until a fresh boot reads the partition.
esp_err_t publish(const decltype(state)& next) {
    if (auto status = save(encode(next)); status != ESP_OK) {
        return status;
    }
    state = next;
    return ESP_OK;
}

struct Socket {
    int fd{::socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP)};
    Socket() = default;
    Socket(const Socket&) = delete;
    Socket& operator=(const Socket&) = delete;
    ~Socket() {
        if (fd >= 0) {
            close(fd);
        }
    }
};

sockaddr_in address(const char* ip, unsigned port) {
    sockaddr_in result{};
    result.sin_family = AF_INET;
    result.sin_port = htons(port);
    result.sin_addr.s_addr = inet_addr(ip);
    return result;
}

std::optional<Reading> receive(int fd, Clock::time_point deadline) {
    std::array<std::uint8_t, Packet{}.size() + 1> buffer{};
    while (Clock::now() < deadline) {
        const auto left = std::chrono::ceil<std::chrono::milliseconds>(deadline - Clock::now());
        if (left <= 0ms) {
            break;
        }
        pollfd event{fd, POLLIN, 0};
        const int ready = poll(&event, 1, static_cast<int>(left.count()));
        if (ready < 0 && errno == EINTR) {
            continue;
        }
        if (ready <= 0) {
            break;
        }
        const auto count = recv(fd, buffer.data(), buffer.size(), MSG_DONTWAIT);
        if (count < 0) {
            break;
        }
        if (auto r = unpack(incoming, std::span{buffer}.first(count)); r && Clock::now() < deadline) {
            return r;
        }
    }
    return std::nullopt;
}

bool send_reading(int fd, Kind kind, Reading r) {
    const auto packet = pack(kind, r);
    return send(fd, packet.data(), packet.size(), MSG_DONTWAIT) == static_cast<ssize_t>(packet.size());
}

#ifdef CONFIG_HALOW_AP_MODE
esp_err_t serve(int fd, bool faults) {
    for (;;) {
        const auto r = receive(fd, Clock::now() + 1s);
        if (!r) {
            std::this_thread::sleep_for(10ms);
            continue;
        }
        auto next = state;
        const auto action = accept(next, *r);
        if (action == Action::reject) {
            continue;
        }
        if (action == Action::applied) {
            if (auto err = publish(next); err != ESP_OK) {
                return err;
            }
            std::printf("LINK apply id=%" PRIu32 " sum=%" PRIu32 "\n", state.last, state.sum);
            if (faults && state.last == 2) {
                std::puts("LINK drop id=2");
                continue;
            }
            if (faults && (state.last == 4 || state.last == 8)) {
                std::printf("LINK hold id=%" PRIu32 "\n", state.last);
                return ESP_OK;  // The fixture resets this board before any ACK.
            }
        } else {
            std::printf("LINK duplicate id=%" PRIu32 " sum=%" PRIu32 "\n", state.last, state.sum);
        }
        if (!send_reading(fd, Kind::ack, *r)) {
            std::printf("LINK unsent id=%" PRIu32 "\n", state.last);
        }
    }
}
#else
esp_err_t drain(int fd, bool faults) {
    unsigned attempt{};
    while (const auto r = front(state)) {
        if (!radio_ready()) {
            std::this_thread::sleep_for(250ms);
            continue;
        }
        const auto deadline = Clock::now() + 750ms;
        ++attempt;
        const bool sent = send_reading(fd, Kind::data, *r);
        std::printf("LINK send id=%" PRIu32 " attempt=%u sent=%d\n", r->id, attempt, sent);
        auto next = state;
        bool matched{};
        while (sent && !matched) {
            const auto ack = receive(fd, deadline);
            if (!ack) {
                break;
            }
            matched = confirm(next, *ack);
        }
        if (!matched) {
            std::this_thread::sleep_for(250ms);
            continue;
        }
        if (faults && r->id == 6) {
            std::puts("LINK hold id=6");
            return ESP_OK;  // The matching ACK has arrived. The stored queue still starts at 6.
        }
        // Pop and refill in the same commit. The next ID comes from the saved queue.
        generate(next);
        if (auto err = publish(next); err != ESP_OK) {
            return err;
        }
        std::printf("LINK confirmed id=%" PRIu32 " used=%" PRIu32 "\n", r->id, state.used);
        attempt = 0;
    }
    std::printf("LINK drained next=%" PRIu32 "\n", state.first);
    return ESP_OK;
}
#endif
}  // namespace

esp_err_t prepare(std::uint32_t run, bool seed) {
    if (auto err = open_store(); err != ESP_OK) {
        return err;
    }
    if (seed) {
        decltype(state) fresh{.run = run};
#ifndef CONFIG_HALOW_AP_MODE
        while (generate(fresh)) {}
        unsigned blocked{};
        for (unsigned i = 0; i < 1024; ++i) {
            if (!generate(fresh)) {
                ++blocked;
            }
        }
        std::printf("LINK pressure blocked=%u capacity=%zu\n", blocked, fresh.values.size());
#endif
        if (auto err = publish(fresh); err != ESP_OK) {
            return err;
        }
    }
    const auto image = load();
    if (!image) {
        return image.error();
    }
#ifdef CONFIG_HALOW_AP_MODE
    const auto saved = ledger(*image);
#else
    const auto saved = outbox(*image);
#endif
    if (!saved || saved->run != run) {
        return ESP_ERR_INVALID_STATE;
    }
    state = *saved;
#ifdef CONFIG_HALOW_AP_MODE
    std::printf("LINK state run=%" PRIu32 " last=%" PRIu32 " sum=%" PRIu32 "\n",
                run, state.last, state.sum);
#else
    std::printf("LINK state run=%" PRIu32 " first=%" PRIu32 " used=%" PRIu32 "\n",
                run, state.first, state.used);
#endif
    return ESP_OK;
}

esp_err_t exchange(bool faults) {
    const auto limit = Clock::now() + 45s;
    while (!radio_ready()) {
        if (Clock::now() >= limit) {
            return ESP_FAIL;
        }
        std::this_thread::sleep_for(100ms);
    }
    Socket socket;
    const auto local = address(radio_address(), local_port);
#ifdef CONFIG_HALOW_AP_MODE
    const auto peer = address(BENCH_STATION_ADDRESS, peer_port);
#else
    const auto peer = address(BENCH_AP_ADDRESS, peer_port);
#endif
    if (socket.fd < 0 || bind(socket.fd, reinterpret_cast<const sockaddr*>(&local), sizeof(local)) ||
        connect(socket.fd, reinterpret_cast<const sockaddr*>(&peer), sizeof(peer))) {
        return ESP_FAIL;
    }
    std::printf("WIFI ip=%s\n", radio_address());
#ifdef CONFIG_HALOW_AP_MODE
    return serve(socket.fd, faults);
#else
    return drain(socket.fd, faults);
#endif
}
}  // namespace telemetry
