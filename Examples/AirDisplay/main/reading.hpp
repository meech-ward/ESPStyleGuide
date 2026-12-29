#pragma once

#include "../../AirStation/snapshot.hpp"

#include <charconv>
#include <string_view>

namespace air {

namespace detail {

template<class T>
bool take(std::string_view& text, std::string_view name, T& output, int base = 10) {
    if (!text.starts_with(name)) {
        return false;
    }
    text.remove_prefix(name.size());
    const auto end = text.data() + text.size();
    const auto [after, ec] = std::from_chars(text.data(), end, output, base);
    if (ec != std::errc{} || (base == 16 && after - text.data() != 16)) {
        return false;
    }
    text.remove_prefix(after - text.data());
    return true;
}

}  // namespace detail

// One small response grammar, shared with Control/Wifi's /latest endpoint.
[[nodiscard]] inline std::expected<Report, State> parse(std::string_view text) {
    using detail::take;
    Report result{};
    if (text.starts_with("EMPTY ")) {
        text.remove_prefix(5);
    } else {
        auto& s = result.sample.emplace();
        if (!take(text, "SAMPLE boot=", s.boot, 16) ||
            !take(text, " seq=", s.sequence) || !s.sequence ||
            !take(text, " ppm=", s.ppm) || s.ppm > 65'535 ||
            !take(text, " temp_mc=", s.temp_mc) || s.temp_mc < -45'000 || s.temp_mc > 130'000 ||
            !take(text, " rh_milli=", s.rh_milli) || s.rh_milli > 100'000 ||
            !take(text, " age_ms=", result.age_ms)) {
            return std::unexpected(State::invalid);
        }
    }
    if (!take(text, " error=", result.error) || !text.empty()) {
        return std::unexpected(State::invalid);
    }
    return result;
}

enum class Page { co2, temperature, humidity };

struct Dial {
    Page page{Page::co2};
    bool pressed{};

    bool touch(bool down) {
        const bool advance = down && !pressed;
        pressed = down;
        if (advance) {
            page = static_cast<Page>((static_cast<int>(page) + 1) % 3);
        }
        return advance;
    }
};

}  // namespace air
