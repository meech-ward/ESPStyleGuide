#include "flash_ring.hpp"

#include <driver/usb_serial_jtag.h>
#include <driver/usb_serial_jtag_vfs.h>
#include <esp_app_desc.h>
#include <esp_rom_sys.h>
#include <esp_timer.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>

#include <array>
#include <cinttypes>
#include <cstdio>
#include <string_view>

#if !CONFIG_IDF_TARGET_ESP32C6 || !CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG || !CONFIG_ESPTOOLPY_FLASHSIZE_4MB
#error "Use the 4 MB XIAO ESP32-C6 with USB Serial/JTAG."
#endif

namespace {

static_assert(configTICK_RATE_HZ == 100);
static_assert(CONFIG_SPI_FLASH_ERASE_YIELD_DURATION_MS == 20);
static_assert(CONFIG_SPI_FLASH_ERASE_YIELD_TICKS == 1);

struct Timing {
    std::int64_t elapsed_us{}, wait_us{};
    unsigned calls{}, ticks{};
};

struct Pair {
    Timing save;
    Timing release;
    unsigned phase_us;
    bool read_first, wait_first;
};

thread_local Timing* active{};
std::array<Pair, 48> pairs{};

bool measure(Timing& result, auto action) {
    const auto begin = esp_timer_get_time();
    active = &result;
    const auto status = action();
    active = nullptr;
    result.elapsed_us = esp_timer_get_time() - begin;
    return status.has_value();
}

offline::Sample sample(unsigned n) {
    return {0x5041434500000001ULL, n * 5000ULL, 7, n, 21'500, 44'000, 670};
}

bool align_queue(offline::FlashRing& ring) {
    if (!ring.open() || ring.size()) {
        return false;
    }
    // Keep the entire timed block in one sector on either blank or
    // previously drained media. Retire the first slot of the new sector.
    for (unsigned n = 1; n <= 64; ++n) {
        const auto value = sample(n);
        if (!ring.append(value) || !ring.acknowledge(value.id())) {
            return false;
        }
        if (ring.metrics().erases) {
            return true;
        }
    }
    return false;
}

void pace(unsigned phase_us) {
    vTaskDelay(4);
    if (phase_us) {
        esp_rom_delay_us(phase_us);
    }
}

bool run() {
    offline::FlashRing ring;
    if (!align_queue(ring)) {
        return false;
    }
    const auto* part = esp_partition_find_first(ESP_PARTITION_TYPE_DATA,
                                                static_cast<esp_partition_subtype_t>(0x40), "outbox");
    if (!part) {
        return false;
    }
    const auto before = ring.metrics();
    for (unsigned i = 0; i < pairs.size(); ++i) {
        // Rotate the order of four conditions within each phase block.
        auto& pair = pairs[i];
        const auto mode = (i + i / 4) % 4;
        pair.read_first = mode & 1;
        pair.wait_first = mode & 2;
        pair.phase_us = (i / 4 % 4) * 2500;
        const auto value = sample(i + 101);
        pace(pair.phase_us);
        std::array<std::byte, 64> header{};
        if (pair.read_first && esp_partition_read(part, 0, header.data(), header.size()) != ESP_OK) {
            return false;
        }
        if (!measure(pair.save, [&] { return ring.append(value); })) {
            return false;
        }
        if (pair.wait_first) {
            pace(pair.phase_us);
        }
        if (!measure(pair.release, [&] { return ring.acknowledge(value.id()); })) {
            return false;
        }
    }
    const auto after = ring.metrics();
    return !ring.size() && after.erases == before.erases &&
           after.programmed_bytes - before.programmed_bytes == 60 * pairs.size() &&
           ring.open() && !ring.size();
}

void print(const char* label, const Timing& t) {
    std::printf(" %s=%" PRId64 ",%" PRId64 ",%u,%u", label, t.elapsed_us, t.wait_us, t.calls, t.ticks);
}

}  // namespace

// Linker instrumentation only. Keep the original delay and its tick count.
// Task-local state keeps other tasks' waits out of the active measurement.
extern "C" void __real_vTaskDelay(TickType_t ticks);

extern "C" void __wrap_vTaskDelay(TickType_t ticks) {
    if (!active) {
        __real_vTaskDelay(ticks);
        return;
    }
    const auto start = esp_timer_get_time();
    __real_vTaskDelay(ticks);
    active->wait_us += esp_timer_get_time() - start;
    active->ticks += ticks;
    ++active->calls;
}

extern "C" void app_main() {
    usb_serial_jtag_driver_config_t config{.tx_buffer_size = 2048, .rx_buffer_size = 256};
    ESP_ERROR_CHECK(usb_serial_jtag_driver_install(&config));
    usb_serial_jtag_vfs_use_driver();
    std::printf("PACE ready elf=");
    for (const auto byte : esp_app_get_description()->app_elf_sha256) {
        std::printf("%02x", unsigned(byte));
    }
    std::putchar('\n');
    std::fflush(stdout);
    constexpr std::string_view command = "MEASURE\n";
    unsigned pos{};
    while (pos < command.size()) {
        char c{};
        if (usb_serial_jtag_read_bytes(&c, 1, portMAX_DELAY) != 1 || (!pos && c == '\n')) {
            continue;
        }
        if (c != command[pos++]) {
            std::puts("PACE fault=command");
            return;
        }
    }
    if (!run()) {
        std::puts("PACE fault=storage");
        return;
    }
    unsigned n = 0;
    for (const auto& pair : pairs) {
        std::printf("PACE n=%u phase_us=%u read_first=%u wait_first=%u",
                    ++n, pair.phase_us, unsigned(pair.read_first), unsigned(pair.wait_first));
        print("save", pair.save);
        print("release", pair.release);
        std::putchar('\n');
    }
    std::puts("PACE done depth=0 bytes=2880 erases=0");
    std::fflush(stdout);
}
