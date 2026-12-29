#pragma once

#include <charconv>
#include <cstdint>
#include <expected>
#include <string_view>
#include <system_error>

namespace percentage {

enum class Error : unsigned { ok, malformed, out_of_range };
using Level = std::uint8_t;

template<class T>
using Result = std::expected<T, Error>;

// Unsigned decimal only. Consume the whole field, including any trailing bytes.
[[nodiscard]] inline Error read_number(std::string_view field, unsigned& out) {
    if (field.empty()) {
        return Error::malformed;
    }
    const auto* end = field.data() + field.size();
    const auto [next, error] = std::from_chars(field.data(), end, out);
    if (next != end) {
        return Error::malformed;
    }
    if (error == std::errc::result_out_of_range) {
        return Error::out_of_range;
    }
    return error == std::errc{} ? Error::ok : Error::malformed;
}

// Precondition: percent is in [0, 100]. Round to the nearest duty level.
[[nodiscard]] constexpr Level scale(unsigned percent) {
    return static_cast<Level>((percent * 255u + 50u) / 100u);
}

[[nodiscard]] inline Error with_status(std::string_view field, Level& level) {
    unsigned number{};
    if (const auto status = read_number(field, number); status != Error::ok) {
        return status;
    }
    if (number > 100) {
        return Error::out_of_range;
    }
    level = scale(number);
    return Error::ok;
}

// A single conversion at the boundary. No intermediate expected<unsigned, Error>.
[[nodiscard]] inline Result<Level> with_direct(std::string_view field) {
    Level level{};
    if (const auto error = with_status(field, level); error != Error::ok) {
        return std::unexpected(error);
    }
    return level;
}

[[nodiscard]] inline Result<unsigned> number_in(std::string_view field) {
    unsigned number{};
    if (const auto status = read_number(field, number); status != Error::ok) {
        return std::unexpected(status);
    }
    return number;
}

[[nodiscard]] constexpr Result<unsigned> check_percent(unsigned number) {
    if (number > 100) {
        return std::unexpected(Error::out_of_range);
    }
    return number;
}

[[nodiscard]] inline Result<Level> with_guard(std::string_view field) {
    const auto number = number_in(field);
    if (!number) {
        return std::unexpected(number.error());
    }
    if (*number > 100) {
        return std::unexpected(Error::out_of_range);
    }
    return scale(*number);
}

[[nodiscard]] inline Result<Level> with_chain(std::string_view field) {
    return number_in(field).and_then(check_percent).transform(scale);
}

}  // namespace percentage
