#pragma once

#include "history.hpp"
#include <esp_err.h>

// Only the sampler task touches the sensor. It reports each reading before
// blocking on the next conversion. Return after the last cleanup attempt.
using Publish = void (*)(history::Reading);
[[nodiscard]] esp_err_t sample(unsigned count, Publish publish);
