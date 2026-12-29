#pragma once

#include "gauge.hpp"
#include <esp_err.h>
#include <optional>

namespace air {
// The display task owns the panel, touch device and DMA strip until reset.
struct PanelStatus {
    bool active;
    esp_err_t touch_probe;
    std::optional<esp_err_t> clock_probe;
};

[[nodiscard]] PanelStatus start_panel();
[[nodiscard]] bool touched();
[[nodiscard]] esp_err_t render(const View& view, std::uint32_t& fingerprint);
}  // namespace air
