#pragma once

#include <esp_err.h>

#include <cstdint>
#include <expected>

namespace brightness {

enum class Source : std::uint8_t { saved, fallback };

struct Level {
    std::uint8_t value;
    Source source;

    explicit constexpr Level(std::uint8_t v, Source s) : value{v}, source{s} {}
    constexpr bool operator==(const Level&) const = default;
};

// Reads display/brightness synchronously. The application initializes NVS and
// keeps the setting stable through this call. Missing namespace or key uses fallback.
[[nodiscard]] std::expected<Level, esp_err_t> load(std::uint8_t fallback);

}  // namespace brightness
