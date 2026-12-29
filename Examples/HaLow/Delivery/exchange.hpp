#pragma once

#include <esp_err.h>

#include <cstdint>

namespace telemetry {

// The fixture explicitly starts a new series or requires a matching saved series.
[[nodiscard]] esp_err_t prepare(std::uint32_t run, bool seed);
[[nodiscard]] esp_err_t exchange(bool faults);

}  // namespace telemetry
