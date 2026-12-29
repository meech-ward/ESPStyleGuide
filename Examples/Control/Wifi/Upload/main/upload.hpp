#pragma once

#include <esp_err.h>

namespace upload {

[[nodiscard]] esp_err_t start();  // once after join, before accepting requests

// Single sampler, never waits. Drop the newest event if the upload queue is full.
void offer(unsigned sequence, unsigned ppm);

struct Stats {
    unsigned accepted, full, skipped, sent, failed, stale, retries;
};

[[nodiscard]] Stats stats();

}  // namespace upload
