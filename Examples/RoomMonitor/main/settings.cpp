#include "settings.hpp"

#include <nvs.h>
#include <nvs_flash.h>

namespace room {
namespace {
constexpr char partition[] = "room_cfg";
constexpr char group[] = "monitor";
constexpr char key[] = "limit";
}

// Only this store owns room_cfg. Never remount the system's shared NVS.
int Settings::prepare() {
    if (mount_ == Mount::recover) {
        const auto closed = nvs_flash_deinit_partition(partition);
        if (closed != ESP_OK) {
            return closed;
        }
        mount_ = Mount::closed;
    }
    if (mount_ == Mount::closed) {
        const auto status = nvs_flash_init_partition(partition);
        if (status != ESP_OK) {
            return status;
        }
        mount_ = Mount::ready;
    }
    return ESP_OK;
}

Lookup Settings::restore() {
    if (const auto status = prepare(); status != ESP_OK) {
        return std::unexpected(status);
    }
    nvs_handle_t handle{};
    const auto opened = nvs_open_from_partition(partition, group, NVS_READONLY, &handle);
    if (opened == ESP_ERR_NVS_NOT_FOUND) {
        return std::nullopt;
    }
    if (opened != ESP_OK) {
        mount_ = Mount::recover;
        return std::unexpected(opened);
    }
    std::uint16_t ppm{};
    auto status = nvs_get_u16(handle, key, &ppm);
    if (status == ESP_ERR_NVS_NOT_FOUND) {
        nvs_type_t type{};
        status = nvs_find_key(handle, key, &type);
        if (status == ESP_OK) {
            status = type == NVS_TYPE_U16 ? ESP_ERR_INVALID_STATE : ESP_ERR_NVS_TYPE_MISMATCH;
        }
    }
    nvs_close(handle);
    if (status == ESP_ERR_NVS_NOT_FOUND) {
        return std::nullopt;
    }
    if (status != ESP_OK || !valid_limit(ppm)) {
        mount_ = Mount::recover;
        return std::unexpected(status != ESP_OK ? status : ESP_ERR_INVALID_STATE);
    }
    return ppm;
}

Save Settings::write(std::uint16_t ppm) {
    if (const auto status = prepare(); status != ESP_OK) {
        return std::unexpected(SaveFailure{status, false});
    }
    nvs_handle_t handle{};
    const auto opened = nvs_open_from_partition(partition, group, NVS_READWRITE, &handle);
    if (opened != ESP_OK) {
        mount_ = Mount::recover;
        return std::unexpected(SaveFailure{opened, false});
    }
    auto status = nvs_set_u16(handle, key, ppm);
    if (status == ESP_OK) {
        status = nvs_commit(handle);
    }
    nvs_close(handle);
    if (status != ESP_OK) {
        mount_ = Mount::recover;
        return std::unexpected(SaveFailure{status, true});
    }
    return {};
}

}  // namespace room
