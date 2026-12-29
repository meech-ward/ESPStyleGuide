#pragma once

#include <esp_err.h>

#include <cstdint>
#include <string_view>

namespace subscriber {
struct Stats {
    std::uint32_t subscriptions{};
    std::uint32_t notifications{};
    std::uint32_t sequence{};
    std::uint32_t drops{};
    std::uint32_t stack_left{};
};

// Start once after the app has initialized NVS and Wi-Fi. The host and
// subscriber live until reset.
[[nodiscard]] esp_err_t start();
// A true result means the worker accepted the command into its queue.
// The connection change happens later and can still fail.
[[nodiscard]] bool watch(std::string_view boot);
[[nodiscard]] bool stop();
[[nodiscard]] Stats stats();
}  // namespace subscriber
