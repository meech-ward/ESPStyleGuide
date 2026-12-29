#include "probe.hpp"

#include <driver/sdspi_host.h>
#include <driver/spi_master.h>
#include <driver/usb_serial_jtag.h>
#include <driver/usb_serial_jtag_vfs.h>
#include <esp_app_desc.h>
#include <esp_flash.h>
#include <esp_heap_caps.h>
#include <esp_psram.h>
#include <esp_system.h>
#include <esp_timer.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>

#include <array>
#include <cinttypes>
#include <cstdio>
#include <string_view>

#if !CONFIG_IDF_TARGET_ESP32S3 || !CONFIG_ESPTOOLPY_FLASHSIZE_8MB || !CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG
#error "Use the 8 MB XIAO ESP32-S3 Sense with USB Serial/JTAG."
#endif

namespace {

sense::Bus open_bus() {
    spi_bus_config_t pins{};
    pins.sclk_io_num = 7;
    pins.miso_io_num = 8;
    pins.mosi_io_num = 9;
    pins.quadwp_io_num = pins.quadhd_io_num = -1;
    pins.data4_io_num = pins.data5_io_num = pins.data6_io_num = pins.data7_io_num = -1;
    sdspi_device_config_t device = SDSPI_DEVICE_CONFIG_DEFAULT();
    device.gpio_cs = GPIO_NUM_21;  // No LED task on this pin.

    const auto bus = spi_bus_initialize(device.host_id, &pins, SDSPI_DEFAULT_DMA);
    if (bus != ESP_OK) {
        return std::unexpected(sense::Failure{"bus", bus});
    }
    const auto driver = sdspi_host_init();
    if (driver != ESP_OK) {
        return std::unexpected(sense::Failure{"driver", driver});
    }
    sdmmc_host_t host = SDSPI_HOST_DEFAULT();
    const auto attach = sdspi_host_init_device(&device, &host.slot);
    if (attach != ESP_OK) {
        return std::unexpected(sense::Failure{"attach", attach});
    }
    return host;
}

void identify() {
    std::uint32_t flash{};
    ESP_ERROR_CHECK(esp_flash_get_physical_size(nullptr, &flash));
    std::printf("CARD sdk=%s chip=%s flash=%" PRIu32 " psram=%zu elf=",
                esp_get_idf_version(), CONFIG_IDF_TARGET, flash, esp_psram_get_size());
    for (const auto byte : esp_app_get_description()->app_elf_sha256) {
        std::printf("%02x", unsigned(byte));
    }
    std::putchar('\n');
}

void check(sense::Bus& bus, unsigned n) {
    const auto start = esp_timer_get_time();
    const auto result = sense::probe(bus);
    const auto elapsed = esp_timer_get_time() - start;
    if (result) {
        std::printf("CARD n=%u sectors=%d sector_bytes=%d clock_khz=%d",
                    n, result->sectors, result->sector_bytes, result->clock_khz);
    } else {
        std::printf("CARD n=%u fault=%s code=%d", n, result.error().step, result.error().code);
    }
    std::printf(" us=%" PRId64 " heap=%zu stack=%u\n", elapsed,
                heap_caps_get_free_size(MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT),
                unsigned(uxTaskGetStackHighWaterMark(nullptr)));
    std::puts(result ? "END PASS" : "END FAIL");
}

}  // namespace

extern "C" void app_main() {
    usb_serial_jtag_driver_config_t config{.tx_buffer_size = 2048, .rx_buffer_size = 128};
    ESP_ERROR_CHECK(usb_serial_jtag_driver_install(&config));
    usb_serial_jtag_vfs_use_driver();
    auto bus = open_bus();
    std::puts("CARD ready. Send HELLO or CHECK.");
    std::array<char, 8> line{};
    std::size_t used{};
    unsigned count{};
    for (;;) {
        char c{};
        if (usb_serial_jtag_read_bytes(&c, 1, portMAX_DELAY) != 1) {
            continue;
        }
        if (c != '\r' && c != '\n') {
            if (used < line.size()) {
                line[used++] = c;
            }
            continue;
        }
        const std::string_view command{line.data(), used};
        if (command == "HELLO") {
            identify();
        } else if (command == "CHECK") {
            check(bus, ++count);
        } else if (used) {
            std::puts("COMMANDS HELLO CHECK");
        }
        used = 0;
        std::fflush(stdout);
    }
}
