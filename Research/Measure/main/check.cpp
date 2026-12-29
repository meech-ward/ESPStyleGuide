#include "reference.h"

#include <brightness/load.hpp>
#include <brightness/lookup.hpp>
#include <esp_private/partition_linux.h>
#include <nvs_flash.h>

#include <cstdio>
#include <cstdlib>

#define CHECK(test) do { \
    if (!(test)) { \
        std::fprintf(stderr, "%s:%d failed %s\n", __FILE__, __LINE__, #test); \
        std::abort(); \
    } \
} while (false)

namespace {
using brightness::Level;
using brightness::Source;
constexpr char key[] = "brightness";
unsigned cases = 0;

// Check both against an independent answer. Failures must preserve the caller's LED.
void compare(std::uint8_t fallback, esp_err_t error, std::uint8_t value = 25, bool saved = false) {
    setting_t output{25, false};
    CHECK(load_reference(fallback, &output) == error);
    CHECK(output.value == value && output.saved == saved);
    const auto level = brightness::load(fallback);
    if (error == ESP_OK) {
        CHECK((level && *level == Level{value, saved ? Source::saved : Source::fallback}));
    } else {
        CHECK(!level && level.error() == error);
    }
    ++cases;
}
}  // namespace

extern "C" void app_main() {
    auto* config = esp_partition_get_file_mmap_ctrl_input();
    CHECK(config->flash_file_name[0] == '\0');
    config->remove_dump = true;
    compare(64, ESP_ERR_NVS_NOT_INITIALIZED);
    CHECK(nvs_flash_init() == ESP_OK);
    compare(64, ESP_OK, 64);
    nvs_handle_t handle{};
    CHECK(nvs_open("display", NVS_READONLY, &handle) == ESP_ERR_NVS_NOT_FOUND);
    CHECK(nvs_open("display", NVS_READWRITE, &handle) == ESP_OK);
    compare(0, ESP_OK, 0);
    compare(64, ESP_OK, 64);
    for (unsigned n = 0; n < 256; ++n) {
        const auto byte = static_cast<std::uint8_t>(n);
        CHECK(nvs_set_u8(handle, key, byte) == ESP_OK);
        CHECK(nvs_commit(handle) == ESP_OK);
        compare(64, ESP_OK, byte, true);
        const auto stored = brightness::lookup(handle);
        CHECK(stored && *stored == byte);
    }

    const auto wrong_type = [&] {
        CHECK(nvs_commit(handle) == ESP_OK);
        compare(64, ESP_ERR_NVS_TYPE_MISMATCH);
        const auto result = brightness::lookup(handle);
        CHECK(!result && result.error() == ESP_ERR_NVS_TYPE_MISMATCH);
    };
    CHECK(nvs_set_i32(handle, key, 200) == ESP_OK);
    wrong_type();
    CHECK(nvs_set_u16(handle, key, 200) == ESP_OK);
    wrong_type();
    CHECK(nvs_set_str(handle, key, "200") == ESP_OK);
    wrong_type();
    nvs_close(handle);
    const auto closed = brightness::lookup(handle);
    CHECK(!closed && closed.error() == ESP_ERR_NVS_INVALID_HANDLE);
    CHECK(nvs_flash_deinit() == ESP_OK);
    CHECK(esp_partition_file_munmap() == ESP_OK);
    CHECK(cases == 263);
    std::printf("Passed %u paired C and C++ reads on emulated NVS plus borrowed-handle checks.\n", cases);
    std::fflush(stdout);
    std::_Exit(0);
}
