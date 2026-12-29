#pragma once

#include <esp_timer.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>

#include <array>
#include <cinttypes>
#include <cstdio>

namespace batches {

// Balance each position and each preceding implementation. The caller owns
// the input for the whole series. Validation work is common to every variant.
using Operation = bool (*)(const void*, unsigned);
constexpr unsigned trials = 12;

template<std::size_t N>
constexpr auto order(unsigned trial) {
    static_assert(N == 3 || N == 4);
    using Order = std::array<unsigned, N>;
    if constexpr (N == 3) {
        constexpr Order ways[]{{0, 1, 2}, {1, 2, 0}, {2, 0, 1}, {0, 2, 1}, {2, 1, 0}, {1, 0, 2}};
        return ways[trial % 6];
    } else {
        constexpr Order ways[]{{0, 1, 3, 2}, {1, 2, 0, 3}, {2, 3, 1, 0}, {3, 0, 2, 1}};
        return ways[trial % 4];
    }
}

[[gnu::noinline]] inline std::int64_t measure(Operation op, const void* data, unsigned count) {
    unsigned errors{};
    const auto start = esp_timer_get_time();
    for (unsigned i = 0; i < count; ++i) {
        errors += !op(data, i);
    }
    const auto elapsed = esp_timer_get_time() - start;
    return errors == 0 ? elapsed : -1;
}

template<std::size_t N = 3>
bool compare(const char* name, const void* data, unsigned count, std::array<Operation, N> operations) {
    std::array<std::array<std::int64_t, N>, trials> times{};
    for (const auto op : operations) {
        if (measure(op, data, count) <= 0) {
            std::printf("BATCH_FAIL case=%s stage=warmup\n", name);
            return false;
        }
    }
    for (unsigned t = 0; t < trials; ++t) {
        vTaskDelay(1);
        for (const auto k : order<N>(t)) {
            const auto us = measure(operations[k], data, count);
            if (us <= 0) {
                std::printf("BATCH_FAIL case=%s trial=%u variant=%u\n", name, t + 1, k);
                return false;
            }
            times[t][k] = us;
        }
    }
    for (unsigned t = 0; t < trials; ++t) {
        std::printf("BATCH case=%s trial=%u count=%u", name, t + 1, count);
        for (unsigned k = 0; k < N; ++k) {
            std::printf(" %c_us=%" PRId64, 'a' + k, times[t][k]);
        }
        std::putchar('\n');
    }
    return true;
}
}  // namespace batches
