// Linked only by the coexist-faults bench profile. Keep the real driver,
// radio and receiver. Fail two conversions after two successful readings.
#include <scd4x.h>
#include <host/ble_hs.h>
#include <freertos/task.h>
#include <cstdio>

extern "C" esp_err_t __real_scd4x_read_measurement(scd4x_t*, scd4x_measurement_t*);

extern "C" esp_err_t __wrap_scd4x_read_measurement(scd4x_t* sensor, scd4x_measurement_t* out) {
    static unsigned readings{}, faults{};
    if (readings == 2 && faults < 2) {
        ++faults;
        // Leave time for multiple polls during the retry.
        vTaskDelay(pdMS_TO_TICKS(2200));
        std::printf("TEST read_failure=%u after=%u\n", faults, readings);
        return ESP_ERR_TIMEOUT;
    }
    const auto result = __real_scd4x_read_measurement(sensor, out);
    if (result == ESP_OK) {
        ++readings;
    }
    return result;
}

extern "C" int __real_ble_gatts_notify_custom(uint16_t, uint16_t, os_mbuf*);

extern "C" int __wrap_ble_gatts_notify_custom(uint16_t handle, uint16_t attr, os_mbuf* packet) {
    static unsigned calls{};
    // Reject one submission of reading 2 and one of the first terminal fault.
    // Consume the buffer exactly like the real API does on failure.
    ++calls;
    if (calls == 2 || calls == 4) {
        os_mbuf_free_chain(packet);
        std::printf("TEST reject_notification=%u\n", calls);
        return BLE_HS_ENOMEM;
    }
    return __real_ble_gatts_notify_custom(handle, attr, packet);
}
