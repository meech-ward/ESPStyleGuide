#include <driver/usb_serial_jtag.h>
#include <driver/usb_serial_jtag_vfs.h>
#include <esp_app_desc.h>
#include <esp_chip_info.h>
#include <esp_flash.h>
#include <esp_heap_caps.h>
#include <esp_system.h>
#include <esp_task.h>
#include <esp_timer.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>
#include <nvs_flash.h>

#include <array>
#include <atomic>
#include <cinttypes>
#include <cstdio>
#include <string_view>

bool prepare_storage();
bool check_storage();
bool check_parser();
bool check_recorder();
bool check_delivery();

namespace {

static_assert(__cplusplus > 202302L);
static_assert(configNUMBER_OF_CORES == 2);
#if defined(LABS_SELECTIVE)
constexpr auto profile = "selective";
#elif defined(CONFIG_COMPILER_OPTIMIZATION_PERF)
constexpr auto profile = "speed";
#elif defined(CONFIG_COMPILER_OPTIMIZATION_SIZE)
constexpr auto profile = "size";
#else
#error "Select the size or speed configuration from build.sh"
#endif

void identify() {
    esp_chip_info_t chip{};
    esp_chip_info(&chip);
    std::uint32_t flash{};
    ESP_ERROR_CHECK(esp_flash_get_physical_size(nullptr, &flash));
    std::printf("ESPLABS protocol=1 sdk=%s chip=%s revision=%u cores=%u mhz=%d flash=%" PRIu32
                " core=%d gcc=%s cpp=%ld reset=%d profile=%s elf=",
                esp_get_idf_version(), CONFIG_IDF_TARGET, static_cast<unsigned>(chip.revision),
                static_cast<unsigned>(chip.cores), CONFIG_ESP_DEFAULT_CPU_FREQ_MHZ, flash,
                static_cast<int>(xPortGetCoreID()), __VERSION__, __cplusplus,
                static_cast<int>(esp_reset_reason()), profile);
    for (const auto byte : esp_app_get_description()->app_elf_sha256) {
        std::printf("%02x", static_cast<unsigned>(byte));
    }
    std::putchar('\n');
}

bool init_storage() {
    static bool initialized{};
    if (!initialized) {
        const auto error = nvs_flash_init();
        if (error != ESP_OK) {
            std::printf("NVS_FAIL stage=init error=%d\n", error);
            return false;
        }
        initialized = true;
    }
    return true;
}

void memory(const char* stage) {
    const auto free = heap_caps_get_free_size(MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT);
    const auto minimum = heap_caps_get_minimum_free_size(MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT);
    const auto stack = uxTaskGetStackHighWaterMark(nullptr);
    std::printf("MEM stage=%s free=%zu minimum=%zu stack_left=%u stack_size=%u\n",
                stage, free, minimum, static_cast<unsigned>(stack),
                static_cast<unsigned>(ESP_TASK_MAIN_STACK));
}

// Only this task arms or disarms the timer. The argument stays alive through
// stop_blocking, and cleanup errors are fatal in this disposable test app.
bool check_timer() {
    std::atomic<unsigned> ticks{};
    esp_timer_create_args_t args{};
    args.callback = [](void* p) {
        static_cast<std::atomic<unsigned>*>(p)->fetch_add(1, std::memory_order_relaxed);
    };
    args.arg = &ticks;
    args.name = "pulse";
    esp_timer_handle_t timer{};
    ESP_ERROR_CHECK(esp_timer_create(&args, &timer));
    ESP_ERROR_CHECK(esp_timer_start_periodic(timer, 2000));
    vTaskDelay(pdMS_TO_TICKS(40));
    ESP_ERROR_CHECK(esp_timer_stop_blocking(timer, pdMS_TO_TICKS(250)));
    const unsigned stopped = ticks.load();
    const bool idle = !esp_timer_is_active(timer);
    vTaskDelay(pdMS_TO_TICKS(30));
    const unsigned final_count = ticks.load();
    ESP_ERROR_CHECK(esp_timer_delete(timer));
    std::printf("TIMER stopped=%u final=%u idle=%d\n", stopped, final_count, idle);
    return idle && stopped && stopped == final_count;
}

bool run() {
    if (!init_storage()) {
        return false;
    }
    memory("start");
    if (!check_storage()) {
        return false;
    }
    memory("storage");
    if (!check_parser() || !check_recorder()) {
        return false;
    }
    memory("compute");
    if (!check_delivery() || !check_timer()) {
        return false;
    }
    vTaskDelay(pdMS_TO_TICKS(50));
    memory("finish");
    return heap_caps_check_integrity_all(true);
}

void process(std::string_view command) {
    if (command == "HELLO") {
        identify();
    } else if (command == "PREPARE") {
        std::puts(init_storage() && prepare_storage() ? "PREPARE PASS" : "PREPARE FAIL");
    } else if (command == "RUN") {
        std::puts("BEGIN");
        std::puts(run() ? "END PASS" : "END FAIL");
    } else if (command == "RESTART") {
        std::puts("RESTARTING");
        std::fflush(stdout);
        if (usb_serial_jtag_wait_tx_done(pdMS_TO_TICKS(500)) == ESP_OK) {
            esp_restart();
        }
    } else {
        std::puts("COMMANDS HELLO PREPARE RUN RESTART");
    }
    std::fflush(stdout);
}
}  // namespace

extern "C" void app_main() {
    usb_serial_jtag_driver_config_t config{.tx_buffer_size = 2048, .rx_buffer_size = 256};
    ESP_ERROR_CHECK(usb_serial_jtag_driver_install(&config));
    usb_serial_jtag_vfs_use_driver();
    std::puts("ESP Labs ready. Send HELLO for build details.");
    std::array<char, 32> line{};
    std::size_t used = 0;
    while (true) {
        char ch{};
        if (usb_serial_jtag_read_bytes(&ch, 1, portMAX_DELAY) != 1) {
            continue;
        }
        if (ch == '\r' || ch == '\n') {
            if (used && used < line.size()) {
                process({line.data(), used});
            }
            used = 0;
        } else if (used < line.size()) {
            line[used++] = ch;
        }
    }
}
