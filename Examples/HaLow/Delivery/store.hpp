#pragma once

#include "delivery.hpp"

#include <esp_err.h>

#include <expected>

namespace delivery {

// One owner from open_store() through reset. Only a fresh bench setup may
// seed with save() before load(). Stop on any error and reload on reboot.
[[nodiscard]] esp_err_t open_store();
[[nodiscard]] std::expected<Image, esp_err_t> load();
[[nodiscard]] esp_err_t save(const Image& image);

}  // namespace delivery
