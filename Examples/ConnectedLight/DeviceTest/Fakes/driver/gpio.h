#pragma once
#include <freertos/FreeRTOS.h>
#include <vector>
inline constexpr int GPIO_NUM_15 = 15;
inline constexpr int GPIO_MODE_INPUT_OUTPUT = 3;
inline std::vector<int> writes;
inline void ESP_ERROR_CHECK(int code) { assert(code == 0); }
inline int gpio_set_direction(int pin, int mode) {
    assert(pin == GPIO_NUM_15 && mode == GPIO_MODE_INPUT_OUTPUT && writes.back() == 1);
    return 0;
}
inline int gpio_set_level(int pin, int value) {
    assert(pin == GPIO_NUM_15 && (writes.empty() || locked));
    writes.push_back(value);
    return 0;
}
inline int gpio_get_level(int pin) {
    assert(pin == GPIO_NUM_15 && locked);
    return writes.back();
}
