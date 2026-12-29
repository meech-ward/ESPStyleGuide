#include "subscriber.hpp"
#include "air_ble_observer.hpp"
#include "../../Control/Ble/main/role.hpp"

#include <freertos/FreeRTOS.h>
#include <freertos/semphr.h>
#include <host/util/util.h>
#include <nimble/nimble_port.h>
#include <nimble/nimble_port_freertos.h>

#include <algorithm>
#include <array>
#include <cstdio>

namespace {
// The sync callback can run again after a host reset. Its destination
// outlives app_main, including on a startup timeout.
StaticSemaphore_t sync_storage;
SemaphoreHandle_t synced;
portMUX_TYPE guard = portMUX_INITIALIZER_UNLOCKED;
subscriber::Stats latest;
bool started{};

void host(void*) {
    nimble_port_run();
    nimble_port_freertos_deinit();
}
}  // namespace

void bench::observe(unsigned subscriptions, unsigned notifications, unsigned sequence,
                    unsigned drops, unsigned stack_left) {
    portENTER_CRITICAL(&guard);
    latest = {subscriptions, notifications, sequence, drops, stack_left};
    portEXIT_CRITICAL(&guard);
}

void bench::report(const char* role, const char* identity) {
    std::printf("BLE role=%s id=%s\n", role, identity);
}

namespace subscriber {
esp_err_t start() {
    if (synced) {
        return ESP_ERR_INVALID_STATE;
    }
    synced = xSemaphoreCreateBinaryStatic(&sync_storage);
    if (!synced) {
        return ESP_ERR_NO_MEM;
    }
    if (const auto status = nimble_port_init(); status != ESP_OK) {
        return status;
    }
    if (!bench::try_initialize_role()) {
        return ESP_ERR_NO_MEM;
    }
    ble_hs_cfg.sync_cb = [] { xSemaphoreGive(synced); };
    // IDF 6.1.1's void wrapper aborts if the host task cannot be started.
    if (const auto status = esp_nimble_enable(reinterpret_cast<void*>(host)); status != ESP_OK) {
        return status;
    }
    if (xSemaphoreTake(synced, pdMS_TO_TICKS(5000)) != pdTRUE) {
        return ESP_ERR_TIMEOUT;
    }
    std::uint8_t address_type{};
    if (ble_hs_util_ensure_addr(0) || ble_hs_id_infer_auto(0, &address_type)) {
        return ESP_FAIL;
    }
    if (!bench::try_start_role(address_type)) {
        return ESP_ERR_NO_MEM;
    }
    started = true;
    return ESP_OK;
}

bool watch(std::string_view boot) {
    if (!started || boot.size() != 8 || boot.find_first_not_of("0123456789abcdef") != std::string_view::npos) {
        return false;
    }
    std::array<char, 14> line{'W', 'A', 'T', 'C', 'H', ' '};
    std::copy(boot.begin(), boot.end(), line.begin() + 6);
    return bench::try_command({line.data(), line.size()});
}

bool stop() {
    return started && bench::try_command("STOP");
}

Stats stats() {
    portENTER_CRITICAL(&guard);
    const auto result = latest;
    portEXIT_CRITICAL(&guard);
    return result;
}
}  // namespace subscriber
