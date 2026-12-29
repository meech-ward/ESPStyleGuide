#pragma once

#include <esp_err.h>

// Called by the USB console task. Each check owns its driver until it returns.
[[nodiscard]] esp_err_t check_camera();
[[nodiscard]] esp_err_t check_microphone();
