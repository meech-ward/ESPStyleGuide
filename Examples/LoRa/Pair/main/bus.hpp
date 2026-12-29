#pragma once

#include <driver/spi_master.h>
#include <esp_err.h>

namespace wio {
// One task owns this SPI2 device for the boot. Pass &bus to the Semtech driver.
class Bus {
public:
    Bus() = default;
    Bus(const Bus&) = delete;
    Bus& operator=(const Bus&) = delete;

    [[nodiscard]] esp_err_t open();
    [[nodiscard]] esp_err_t receive_path(bool enabled);
    [[nodiscard]] bool irq() const;
    [[nodiscard]] esp_err_t error() const { return error_; }

private:
    friend struct Hal;
    spi_device_handle_t radio_{};
    mutable esp_err_t error_{};  // Semtech passes its context as const void*.
};
}  // namespace wio
