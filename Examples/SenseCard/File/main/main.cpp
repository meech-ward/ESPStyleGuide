#include "trial.hpp"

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
#include <esp_vfs_fat.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>
#include <unistd.h>

#include <cinttypes>
#include <cstdio>

#if !CONFIG_IDF_TARGET_ESP32S3 || !CONFIG_ESPTOOLPY_FLASHSIZE_8MB || !CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG
#error "Use the 8 MB XIAO ESP32-S3 Sense with USB Serial/JTAG."
#endif
#if CONFIG_FATFS_IMMEDIATE_FSYNC
#error "Measure a single explicit fsync after the last write."
#endif

namespace {

class Card {
public:
    esp_err_t start_bus() {
        spi_bus_config_t pins{};
        pins.sclk_io_num = 7;
        pins.miso_io_num = 8;
        pins.mosi_io_num = 9;
        pins.quadwp_io_num = pins.quadhd_io_num = -1;
        pins.data4_io_num = pins.data5_io_num = pins.data6_io_num = pins.data7_io_num = -1;
        pins.max_transfer_sz = sizeof(trial::Block);
        return spi_bus_initialize(device_.host_id, &pins, SDSPI_DEFAULT_DMA);
    }

    esp_err_t mount() {
        device_.gpio_cs = GPIO_NUM_21;  // No blinking the LED on this pin.
        const sdmmc_host_t host = SDSPI_HOST_DEFAULT();
        esp_vfs_fat_mount_config_t config{};
        config.max_files = 1;
        config.format_if_mount_failed = false;
        return esp_vfs_fat_sdspi_mount("/sd", &host, &device_, &config, &card_);
    }

    esp_err_t unmount() { return esp_vfs_fat_sdcard_unmount("/sd", card_); }
    esp_err_t free_bus() { return spi_bus_free(device_.host_id); }

    int open(int flags) {
        fd_ = ::open("/sd/SDTRIAL.BIN", flags, 0600);
        return fd_;
    }
    ssize_t write(const trial::Block& data) { return ::write(fd_, data.data(), data.size()); }
    ssize_t read(void* data, std::size_t bytes) { return ::read(fd_, data, bytes); }
    int sync() { return ::fsync(fd_); }
    int close() { return ::close(fd_); }
    static std::int64_t now_us() { return esp_timer_get_time(); }

private:
    sdspi_device_config_t device_ = SDSPI_DEVICE_CONFIG_DEFAULT();
    sdmmc_card_t* card_{};
    int fd_{-1};
};

bool identify() {
    std::uint32_t flash{};
    ESP_ERROR_CHECK(esp_flash_get_physical_size(nullptr, &flash));
    const auto psram = esp_psram_get_size();
    std::printf("FILE sdk=%s chip=%s flash=%" PRIu32 " psram=%zu elf=",
                esp_get_idf_version(), CONFIG_IDF_TARGET, flash, psram);
    for (const auto byte : esp_app_get_description()->app_elf_sha256) {
        std::printf("%02x", unsigned(byte));
    }
    std::putchar('\n');
    std::fflush(stdout);
    return flash == 8 * 1024 * 1024 && psram == 8 * 1024 * 1024;
}

// One attempt per boot. Keep the data and timing arrays off the task stack.
void create() {
    if (!identify()) {
        std::puts("FILE fault=profile\nEND FAIL");
        return;
    }
    Card card;
    alignas(4) static trial::Block data;
    static trial::Record record;
    const auto start = card.now_us();
    const auto result = trial::run(card, data, record);
    const auto elapsed = card.now_us() - start;
    const auto heap = heap_caps_get_free_size(MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT);
    const auto stack = uxTaskGetStackHighWaterMark(nullptr);

    if (result) {
        for (std::size_t i = 0; i < trial::blocks; ++i) {
            std::printf("FILE chunk=%zu write_us=%" PRId64 " read_us=%" PRId64 "\n",
                        i + 1, record.write_us[i], record.read_us[i]);
        }
    }
    std::printf("FILE step=%s code=%d accepted=%zu verified=%zu sync_us=%" PRId64
                " close_errno=%d unmount=%d release=%d total_us=%" PRId64 " heap=%zu stack=%u\n",
                result ? "ok" : result.error().step, result ? 0 : result.error().code,
                record.accepted, record.verified, record.sync_us, record.close_errno,
                record.unmount, record.release, elapsed, heap, unsigned(stack));
    std::puts(result ? "END PASS" : "END FAIL");
}

}  // namespace

extern "C" void app_main() {
    usb_serial_jtag_driver_config_t config{.tx_buffer_size = 2048, .rx_buffer_size = 128};
    ESP_ERROR_CHECK(usb_serial_jtag_driver_install(&config));
    usb_serial_jtag_vfs_use_driver();
    std::puts("FILE ready. Send HELLO.");
    trial::Console console;
    for (;;) {
        char c{};
        if (usb_serial_jtag_read_bytes(&c, 1, portMAX_DELAY) != 1) {
            continue;
        }
        switch (console.accept(c)) {
            case trial::Request::none: continue;
            case trial::Request::hello: identify(); break;
            case trial::Request::create: create(); break;
            case trial::Request::refused: std::puts("FILE fault=command\nEND FAIL"); break;
        }
        std::fflush(stdout);
    }
}
