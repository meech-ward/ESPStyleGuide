#include "choice.hpp"
#include "reference.h"
#include <brightness/load.hpp>
#include <type_traits>

// Check this benchmark's ABI assumptions on every target.
using Loaded = decltype(brightness::load(0));
static_assert(sizeof(Loaded) == 8);
static_assert(!std::is_constructible_v<Loaded, esp_err_t>);
static_assert(!std::is_default_constructible_v<Loaded>);

// A fixed caller consumes the value, its source and the exact status. The
// linker retains this function but nothing accesses NVS at boot.
extern "C" esp_err_t read_setting(std::uint8_t fallback, setting_t* output) {
#if USE_EXPECTED
    const auto level = brightness::load(fallback);
    if (!level) {
        return level.error();
    }
    *output = {level->value, level->source == brightness::Source::saved};
    return ESP_OK;
#else
    return load_reference(fallback, output);
#endif
}

extern "C" void app_main() {}
