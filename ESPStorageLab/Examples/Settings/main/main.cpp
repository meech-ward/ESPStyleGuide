#include <brightness/load.hpp>

#include <cstdint>
#include <cstdio>

namespace {

constexpr std::uint8_t default_brightness = 64;

struct Led {
    std::uint8_t brightness;
};

[[nodiscard]] esp_err_t restore_brightness(Led& led) {
    const auto level = brightness::load(default_brightness);
    if (!level) {
        return level.error();
    }
    led.brightness = level->value;
    return ESP_OK;
}

}  // namespace

// Independent entry points for the host tests and the firmware link check.
extern "C" void preview_startup() {
    Led led{.brightness = 25};
    if (const auto status = restore_brightness(led); status != ESP_OK) {
        std::printf("Restore failed (%d)\n", status);
    }
    std::printf("LED %u\n", static_cast<unsigned>(led.brightness));
}

extern "C" void show_brightness() {
    const auto level = brightness::load(default_brightness);
    if (!level) {
        std::printf("Brightness read failed (%d)\n", level.error());
        return;
    }
    std::printf("Brightness %u (%s)\n", static_cast<unsigned>(level->value),
                level->source == brightness::Source::saved ? "saved" : "default");
}

extern "C" void app_main() {
    std::puts("Link check only. No settings opened.");
}
