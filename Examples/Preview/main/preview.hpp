#pragma once

#include <esp_err.h>

namespace preview {
struct Stats {
    unsigned connected{};
    unsigned active{};
    unsigned sent{};
    unsigned busy{};
    unsigned denied{};
    unsigned waiting{};
    unsigned errors{};
    unsigned expired{};
    unsigned max_send_us{};
    unsigned stack_left{};
};

[[nodiscard]] esp_err_t start();
[[nodiscard]] Stats stats();
void expire_idle();
void fail_next_allocation();
}  // namespace preview
