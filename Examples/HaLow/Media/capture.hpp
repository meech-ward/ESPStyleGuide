#pragma once

#include <esp_err.h>

#include <cstdint>
#include <span>

namespace capture {

// Station only. Start once per boot. Both sensors keep running across reconnects.
[[nodiscard]] esp_err_t start();

// One sender. Borrow the latest verified test pattern without waiting. Empty
// means there is no fresh preview. Release each nonempty view before the next.
[[nodiscard]] std::span<const std::uint8_t> frame();
void release();

// Call between borrows. Each period counts the work done by both producers
// including preview replacements and microphone DMA overruns.
void begin_period();
void report();

}  // namespace capture
