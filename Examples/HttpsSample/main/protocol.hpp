#pragma once

#include <charconv>
#include <cstdint>
#include <expected>
#include <optional>
#include <string_view>

namespace telemetry {

struct Reading {
    unsigned sequence;
    unsigned value;
};

enum class Failure { setup, open, certificate, write, headers, busy, timeout, size, status, reply };
using Result = std::expected<void, Failure>;

[[nodiscard]] constexpr bool retry(Failure error, unsigned attempt) {
    return attempt == 1 && (error == Failure::busy || error == Failure::timeout);
}

[[nodiscard]] constexpr Result response(int status, std::int64_t length, bool chunked) {
    if (status == 503) {
        return std::unexpected(Failure::busy);
    }
    if (status != 200) {
        return std::unexpected(Failure::status);
    }
    if (chunked || length <= 0 || length > 16) {
        return std::unexpected(Failure::size);
    }
    return {};
}

[[nodiscard]] inline std::optional<std::uint32_t> clock_seconds(std::string_view input) {
    if (input.size() != 16 || !input.starts_with("CLOCK ")) {
        return std::nullopt;
    }
    std::uint32_t seconds{};
    const auto end = input.data() + input.size();
    const auto [after, error] = std::from_chars(input.data() + 6, end, seconds);
    if (error != std::errc{} || after != end || seconds < 1'700'000'000) {
        return std::nullopt;
    }
    return seconds;
}

}  // namespace telemetry
