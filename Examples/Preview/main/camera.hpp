#pragma once

#include <esp_err.h>

#include <cstddef>
#include <cstdint>
#include <optional>
#include <span>

namespace camera {

inline constexpr std::size_t capacity = 65'536;

struct Frame {
    std::uint32_t sequence;
    std::uint32_t age_ms;
    std::size_t bytes;
};

struct Stats {
    std::uint32_t sequence{};
    std::uint32_t acquired{};
    std::uint32_t returned{};
    std::uint32_t errors{};
    std::uint32_t stack_left{};
    std::uint32_t hold_us{};
    esp_err_t status{ESP_ERR_INVALID_STATE};
};

// Start once, before serving requests. A failure leaves the other services usable.
[[nodiscard]] esp_err_t start();
[[nodiscard]] Stats stats();

// Copies one verified color-bar JPEG. Readers can skip duplicates by sequence.
// Empty when unavailable, older than 500 ms or the caller's buffer is too small.
[[nodiscard]] std::optional<Frame> copy(std::span<std::uint8_t> out);

}  // namespace camera
