#pragma once

#include <esp_err.h>

namespace room {
class Service;
[[nodiscard]] esp_err_t start_web(Service& service);
}
