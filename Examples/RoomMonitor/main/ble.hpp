#pragma once

#include <esp_err.h>

namespace room {

class Service;

// Start once after NVS. The service must outlive the NimBLE host.
[[nodiscard]] esp_err_t start_ble(Service& service);

}  // namespace room
