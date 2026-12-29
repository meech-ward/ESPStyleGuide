#pragma once

#include <nvs.h>

#include <cstdint>
#include <expected>
#include <optional>

namespace brightness {

// Borrows an open namespace. Keep the handle valid and the key stable through
// the read and possible type check. Only a confirmed miss means no value.
[[nodiscard]] std::expected<std::optional<std::uint8_t>, esp_err_t>
lookup(nvs_handle_t settings);

}  // namespace brightness
