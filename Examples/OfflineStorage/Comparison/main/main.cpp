#include "storage.hpp"

#if defined(STORE_ram)
#include "../../Ram/ram.hpp"
using Store = offline::Ram<128>;
constexpr auto name = "ram";
constexpr bool persistent = false;
#elif defined(STORE_flash)
#include "../../FlashRing/flash_ring.hpp"
using Store = offline::FlashRing;
constexpr auto name = "flash";
constexpr bool persistent = true;
#elif defined(STORE_littlefs)
#include "little_fs.hpp"
using Store = offline::LittleFs;
constexpr auto name = "littlefs";
constexpr bool persistent = true;
#else
#error "Select the storage backend"
#endif

#include <driver/usb_serial_jtag.h>
#include <driver/usb_serial_jtag_vfs.h>
#include <esp_app_desc.h>
#include <esp_heap_caps.h>
#include <esp_partition.h>
#include <esp_timer.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>

#include <algorithm>
#include <array>
#include <cinttypes>
#include <cstdio>
#include <string_view>

namespace {

Store store;

struct Timing {
    std::uint32_t count{}, maximum{};
    std::uint64_t total{};

    void record(std::int64_t start) {
        const auto elapsed = std::uint32_t(esp_timer_get_time() - start);
        total += elapsed;
        maximum = std::max(maximum, elapsed);
        ++count;
    }
};

[[nodiscard]] std::uint32_t task_time() {
    // Force a context switch to account for the current slice.
    vTaskDelay(1);
    TaskStatus_t task{};
    vTaskGetInfo(xTaskGetCurrentTaskHandle(), &task, pdFALSE, eInvalid);
    return task.ulRunTimeCounter;
}

struct Phase {
    offline::Metrics before{store.metrics()};
    std::uint32_t cpu{task_time()};
    std::int64_t wall{esp_timer_get_time()};
    Timing writes{}, acks{};

    void report(const char* phase) const {
        const auto elapsed = esp_timer_get_time() - wall;
        const auto used = task_time() - cpu;
        const auto after = store.metrics();
        std::printf("PHASE %s depth=%u writes=%u sum_us=%" PRIu64 " max_us=%u acks=%u ack_us=%" PRIu64
                    " ack_max=%u wall_us=%" PRId64 " task_us=%u bytes=%" PRIu64 " erases=%" PRIu64
                    " stack=%u heap=%zu\n",
                    phase, unsigned(store.size()), unsigned(writes.count), writes.total, unsigned(writes.maximum),
                    unsigned(acks.count), acks.total, unsigned(acks.maximum), elapsed, unsigned(used),
                    after.programmed_bytes - before.programmed_bytes, after.erases - before.erases,
                    unsigned(uxTaskGetStackHighWaterMark(nullptr)),
                    heap_caps_get_minimum_free_size(MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT));
    }
};

[[nodiscard]] offline::Sample sample(unsigned n) {
    return {0xaabbccdd11223344, 5'000ULL * n, 7, n, -1234, 45678, std::uint16_t(400 + n % 700)};
}

[[nodiscard]] bool saved(unsigned n, Phase& phase) {
    const auto begin = esp_timer_get_time();
    const auto result = store.append(sample(n));
    phase.writes.record(begin);
    if (!result) {
        std::printf("ERROR append n=%u reason=%d\n", n, int(result.error()));
    }
    return result.has_value();
}

[[nodiscard]] bool released(unsigned n, Phase& phase) {
    const auto first = store.oldest();
    if (!first || !*first || **first != sample(n)) {
        std::printf("ERROR head n=%u\n", n);
        return false;
    }
    const auto begin = esp_timer_get_time();
    const auto result = store.acknowledge(sample(n).id());
    phase.acks.record(begin);
    if (!result) {
        std::printf("ERROR acknowledge n=%u reason=%d\n", n, int(result.error()));
    }
    return result.has_value();
}

[[nodiscard]] bool empty() {
    const auto first = store.oldest();
    return first && !*first && !store.size();
}

void pause(unsigned n) {
    if (n % 16 == 0) {
        vTaskDelay(1);
    }
}

[[nodiscard]] bool exercise() {
    Phase steady;
    for (unsigned n = 1; n <= 512; ++n) {
        if (!saved(n, steady) || (n > 96 && !released(n - 96, steady))) {
            return false;
        }
        pause(n);
    }
    for (unsigned n = 417; n <= 512; ++n) {
        if (!released(n, steady)) {
            return false;
        }
        pause(n);
    }
    steady.report("steady");
    if (!empty()) {
        return false;
    }
    Phase fill;
    const auto capacity = store.capacity();
    for (unsigned n = 1; n <= capacity; ++n) {
        if (!saved(n + 512, fill)) {
            return false;
        }
        pause(n);
    }
    if (store.append(sample(513 + capacity)) != std::unexpected(offline::Error::full) ||
        store.acknowledge(sample(514).id()) != std::unexpected(offline::Error::stale) ||
        !released(513, fill) || !saved(513 + capacity, fill)) {
        return false;
    }
    fill.report("full");
    return store.size() == capacity;
}

[[nodiscard]] bool verify() {
    const auto expected = persistent ? store.capacity() : 0u;
    if (store.size() != expected) {
        return false;
    }
    Phase drain;
    for (unsigned n = 0; n < expected; ++n) {
        if (!released(n + 514, drain)) {
            return false;
        }
        pause(n);
    }
    drain.report("drain");
    return empty();
}

[[nodiscard]] bool clear_partition() {
    const auto* part = esp_partition_find_first(ESP_PARTITION_TYPE_DATA,
                                                static_cast<esp_partition_subtype_t>(0x40), "outbox");
    return part && !part->encrypted && part->address == 0x320000 && part->size == 0x40000 &&
           esp_partition_erase_range(part, 0, part->size) == ESP_OK;
}

[[nodiscard]] bool run(std::string_view command) {
    const auto* app = esp_app_get_description();
    std::printf("BENCH store=%s object=%zu sample=%zu elf=", name, sizeof(store), sizeof(offline::Sample));
    for (const auto byte : app->app_elf_sha256) {
        std::printf("%02x", unsigned(byte));
    }
    std::putchar('\n');
    if (command == "CLEAR OUTBOX") {
        return persistent && clear_partition();
    }
    if (command != "START EMPTY" && command != "VERIFY") {
        return false;
    }
    const auto begin = esp_timer_get_time();
    const auto status = store.open();
    if (!status) {
        std::printf("ERROR open reason=%d\n", int(status.error()));
        return false;
    }
    std::printf("OPEN capacity=%u depth=%u us=%" PRId64 " bytes=%" PRIu64 " erases=%" PRIu64 "\n",
                unsigned(store.capacity()), unsigned(store.size()), esp_timer_get_time() - begin,
                store.metrics().programmed_bytes, store.metrics().erases);
    if (command == "VERIFY") {
        return verify();
    }
    return empty() && store.capacity() >= 97 && exercise();
}

}  // namespace

extern "C" void app_main() {
    usb_serial_jtag_driver_config_t config{.tx_buffer_size = 2048, .rx_buffer_size = 256};
    ESP_ERROR_CHECK(usb_serial_jtag_driver_install(&config));
    usb_serial_jtag_vfs_use_driver();
    std::printf("READY store=%s\n", name);
    std::array<char, 32> command{};
    unsigned length{};
    for (;;) {
        char c{};
        if (usb_serial_jtag_read_bytes(&c, 1, portMAX_DELAY) != 1) {
            continue;
        }
        if (c == '\n') {
            if (!length) {
                continue;
            }
            const bool ok = run({command.data(), length});
            std::printf("END %s\n", ok ? "PASS" : "FAIL");
            return;
        }
        if (length == command.size()) {
            std::puts("END FAIL");
            return;
        }
        command[length++] = c;
    }
}
