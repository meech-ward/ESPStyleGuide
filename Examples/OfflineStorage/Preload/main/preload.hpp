#pragma once

#include "flash_ring.hpp"

#include <charconv>
#include <cstdint>
#include <expected>
#include <optional>
#include <string_view>

namespace preload {

constexpr std::uint64_t destination = ROOM_DESTINATION;
static_assert(destination);

struct Request {
    std::uint64_t boot{};
    std::uint32_t count{};
};

struct Fault {
    const char* reason;
    unsigned confirmed{};
};

[[nodiscard]] inline std::optional<Request> parse(std::string_view line) {
    constexpr auto digits = "0123456789abcdef";
    if (!line.starts_with("FILL ") || line.size() < 23 || line.size() > 26 || line[21] != ' ' || line[22] == '0') {
        return std::nullopt;
    }
    const auto token = line.substr(5, 16);
    if (token.find_first_not_of(digits) != token.npos) {
        return std::nullopt;
    }
    Request request{};
    const auto boot = std::from_chars(token.begin(), token.end(), request.boot, 16);
    const auto count = std::from_chars(line.begin() + 22, line.end(), request.count);
    if (boot.ec != std::errc{} || !request.boot || count.ec != std::errc{} || count.ptr != line.end() ||
        !request.count || request.count > 3969) {
        return std::nullopt;
    }
    return request;
}

[[nodiscard]] constexpr offline::Sample sample(std::uint64_t boot, std::uint32_t i) {
    return {.boot = boot, .time_ms = 5'000ULL * i, .destination = destination,
            .sequence = i, .temp_mc = 20'000 + static_cast<std::int32_t>(i % 1000),
            .rh_milli = 40'000 + i % 5000, .ppm = static_cast<std::uint16_t>(400 + i % 700)};
}

// Opening a blank ring installs the first sector. Validate the whole
// command first, even on a bench dedicated to this experiment.
[[nodiscard]] std::expected<Request, Fault> fill(std::string_view line, auto pause) {
    const auto request = parse(line);
    if (!request) {
        return std::unexpected(Fault{"command"});
    }
    offline::FlashRing ring;
    if (!ring.open()) {
        return std::unexpected(Fault{"open"});
    }
    if (ring.size()) {
        return std::unexpected(Fault{"nonempty"});
    }
    for (unsigned i = 1; i <= request->count; ++i) {
        if (!ring.append(sample(request->boot, i))) {
            return std::unexpected(Fault{"append", i - 1});
        }
        if (i % 16 == 0) {
            pause();
        }
    }

    // A fresh scan checks every committed record without retiring a head.
    if (!ring.open() || ring.size() != request->count || ring.oldest() != offline::Next{sample(request->boot, 1)}) {
        return std::unexpected(Fault{"verify", request->count});
    }
    return *request;
}

}  // namespace preload
