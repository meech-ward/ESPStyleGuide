#pragma once

#include <array>
#include <charconv>
#include <cstdint>
#include <optional>
#include <string_view>

namespace wake {
inline constexpr std::array light_us{100'000U, 500'000U, 1'000'000U};
inline constexpr std::array deep_us{500'000U, 1'500'000U, 3'000'000U};

struct Request {
    std::uint32_t id;
    bool damage;
    bool reverse;
};

[[nodiscard]] constexpr std::optional<Request> parse(std::string_view line) {
    const bool damage = line.starts_with("DAMAGE ");
    const bool reverse = line.starts_with("REVERSE ");
    if (!damage && !reverse && !line.starts_with("RUN ")) {
        return std::nullopt;
    }
    line.remove_prefix(line.find(' ') + 1);
    if (line.size() != 8 || line.find_first_not_of("0123456789abcdef") != line.npos) {
        return std::nullopt;
    }
    std::uint32_t id{};
    const auto result = std::from_chars(line.data(), line.data() + line.size(), id, 16);
    if (result.ec != std::errc{} || !id) {
        return std::nullopt;
    }
    return Request{id, damage, reverse};
}

// A small guard for the two fields that authorize the next sleep.
// Report measurements have no authority to start another cycle.
struct Pending {
    std::uint32_t run;
    std::uint32_t index;
    std::uint32_t guard;

    [[nodiscard]] constexpr bool valid() const {
        return run && index < deep_us.size() && guard == (0x57414b31U ^ run ^ index);
    }
};

[[nodiscard]] constexpr Pending arm(std::uint32_t run, std::uint32_t index) {
    return {run, index, 0x57414b31U ^ run ^ index};
}
}  // namespace wake
