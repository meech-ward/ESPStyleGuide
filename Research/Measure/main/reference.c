#include "reference.h"
#include <nvs.h>

// Same single-owner contract and SDK operations as brightness::load.
// A caller supplies a valid output pointer. A failed operation leaves it alone.
esp_err_t load_reference(uint8_t fallback, setting_t *setting) {
    nvs_handle_t handle;
    esp_err_t err = nvs_open("display", NVS_READONLY, &handle);
    if (err == ESP_ERR_NVS_NOT_FOUND) {
        *setting = (setting_t){fallback, false};
        return ESP_OK;
    }
    if (err != ESP_OK) {
        return err;
    }

    uint8_t saved = 0;
    err = nvs_get_u8(handle, "brightness", &saved);
    if (err == ESP_OK) {
        *setting = (setting_t){saved, true};
    } else if (err == ESP_ERR_NVS_NOT_FOUND) {
        nvs_type_t type;
        err = nvs_find_key(handle, "brightness", &type);
        if (err == ESP_ERR_NVS_NOT_FOUND) {
            *setting = (setting_t){fallback, false};
            err = ESP_OK;
        } else if (err == ESP_OK) {
            err = type == NVS_TYPE_U8 ? ESP_ERR_INVALID_STATE : ESP_ERR_NVS_TYPE_MISMATCH;
        }
    }
    nvs_close(handle);
    return err;
}
