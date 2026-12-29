#include "../Control/control.hpp"
#include "../Control/Ble/main/wire.hpp"
#include "../Control/Wifi/main/commands.hpp"

#include <algorithm>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <expected>
#include <optional>
#include <span>
#include <string_view>

namespace {
using namespace std::chrono_literals;
using control::Rejection;
using control::Time;

// Capture the generation and local receipt time before the owner gets a turn.
struct Message {
    unsigned connection;
    control::Request input;
    Time received;
};

[[nodiscard]] std::optional<Message> text(unsigned connection, std::string_view line, Time received) {
    if (!line.starts_with("SET ")) {
        return {};
    }
    const auto input = control::parse_request(line.substr(4));
    if (!input) {
        return {};
    }
    return Message{connection, *input, received};
}

[[nodiscard]] std::optional<Message> ble(unsigned connection, std::span<const std::uint8_t> payload,
                                         Time received) {
    bench::Write bytes{};
    if (payload.size() != bytes.size()) {
        return {};
    }
    std::ranges::copy(payload, bytes.begin());
    return Message{connection, bench::decode(bytes), received};
}

struct Reading {
    int percent{};
    bool current{};
    bool operator==(const Reading&) const = default;
};

// All operations run in order on one owner. A replacement starts idle.
class Dial {
public:
    [[nodiscard]] unsigned connect() {
        command_.reset();
        return owner_.connect();
    }

    [[nodiscard]] bool disconnect(unsigned connection) {
        if (!owner_.disconnect(connection)) {
            return false;
        }
        command_.reset();
        return true;
    }

    [[nodiscard]] std::expected<void, Rejection> accept(Message message, Time now) {
        const auto result = owner_.request(message.connection, message.input, message.received, now);
        if (!result) {
            return std::unexpected(result.error());
        }
        command_ = *result;
        return {};
    }

    [[nodiscard]] Reading read(Time now) const {
        if (!command_) {
            return {};
        }
        return {command_->at(now), command_->valid_at(now)};
    }

private:
    control::Control owner_;
    std::optional<control::Command> command_;
};
}  // namespace

#define CHECK(test) do { \
    if (!(test)) { \
        std::fprintf(stderr, "handoff.cpp:%d failed %s\n", __LINE__, #test); \
        return 1; \
    } \
} while (false)

int main() {
    Dial dial;
    const Dial& display = dial;
    constexpr Reading idle{};
    constexpr Reading zero{0, true};
    CHECK(display.read(0ms) == idle);

    const auto web = dial.connect();
    char line[] = "SET 7 60";
    const auto first = text(web, line, 10ms);
    line[6] = '0';
    CHECK(first && dial.accept(*first, 30ms));
    CHECK(!text(web, "SET 8 25x", 40ms));
    const auto duplicate = text(web, "SET 7 0", 50ms);
    CHECK(duplicate && dial.accept(*duplicate, 60ms) == std::unexpected(Rejection::out_of_order));
    const auto slow = text(web, "SET 8 40", 70ms);
    CHECK(display.read(259ms) == Reading(60, true));
    CHECK(display.read(260ms) == idle);
    CHECK(slow && dial.accept(*slow, 321ms) == std::unexpected(Rejection::expired));
    const auto retry = text(web, "SET 8 40", 330ms);
    CHECK(retry && dial.accept(*retry, 330ms));
    CHECK(display.read(330ms) == Reading(40, true));
    const auto late_text = text(web, "SET 9 0", 340ms);

    const auto radio = dial.connect();
    CHECK(display.read(350ms) == idle);
    auto payload = bench::encode({1, -25});
    CHECK(!ble(radio, std::span{payload}.first<4>(), 355ms));
    const auto reverse = ble(radio, payload, 360ms);
    payload.fill(0);  // The callback buffer is already reusable.
    CHECK(reverse && dial.accept(*reverse, 380ms));
    CHECK(late_text && dial.accept(*late_text, 390ms) == std::unexpected(Rejection::old_connection));
    CHECK(!dial.disconnect(web));
    const auto invalid = ble(radio, bench::Write{2, 0, 0, 0, 201}, 400ms);
    CHECK(invalid && dial.accept(*invalid, 410ms) == std::unexpected(Rejection::out_of_range));
    const auto delayed = ble(radio, bench::encode({2, -10}), 420ms);
    CHECK(display.read(609ms) == Reading(-25, true));
    CHECK(display.read(610ms) == idle);
    CHECK(delayed && dial.accept(*delayed, 671ms) == std::unexpected(Rejection::expired));

    const auto move = ble(radio, bench::encode({2, 50}), 680ms);
    CHECK(move && dial.accept(*move, 681ms));
    CHECK(display.read(681ms) == Reading(50, true));
    const auto stop = ble(radio, bench::encode({3, 0}), 690ms);
    CHECK(stop && dial.accept(*stop, 691ms));
    CHECK(display.read(691ms) == zero);
    const auto resume = ble(radio, bench::encode({4, -80}), 700ms);
    CHECK(resume && dial.accept(*resume, 701ms));
    CHECK(display.read(701ms) == Reading(-80, true));
    const auto late_ble = ble(radio, bench::encode({5, 0}), 710ms);

    const auto next = dial.connect();
    CHECK(display.read(720ms) == idle);
    const auto fresh = text(next, "SET 1 75", 730ms);
    CHECK(fresh && dial.accept(*fresh, 740ms));
    CHECK(!dial.disconnect(radio));
    CHECK(late_ble && dial.accept(*late_ble, 750ms) == std::unexpected(Rejection::old_connection));
    CHECK(display.read(750ms) == Reading(75, true));
    const auto clear = text(next, "SET 2 0", 760ms);
    CHECK(clear && dial.accept(*clear, 761ms));
    CHECK(display.read(761ms) == zero);
    const auto last = text(next, "SET 3 20", 770ms);
    CHECK(last && dial.accept(*last, 771ms));
    CHECK(display.read(771ms) == Reading(20, true));
    const auto pending = text(next, "SET 4 90", 780ms);
    CHECK(dial.disconnect(next));
    CHECK(display.read(781ms) == idle);
    CHECK(pending && dial.accept(*pending, 790ms) == std::unexpected(Rejection::disconnected));
    CHECK(display.read(790ms) == idle);
    std::puts("Dial passed. Text to BLE and back, stale events, deadlines and explicit zero.");
}
