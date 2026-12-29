#pragma once

#include "protocol.hpp"

namespace telemetry {

inline constexpr auto server = "telemetry.test";

// app_main owns USB between station initialization and provisioning.
void sync_clock();

struct Trace {
    int status{};
    std::int64_t length{};
    std::int64_t header_error{};
    int tls{};
    int flags{};
};

// A fresh client per attempt. The request and trace live until cleanup returns.
[[nodiscard]] Result put(const char* address, const char* expected_name, Reading reading, Trace& trace);
[[nodiscard]] const char* label(Result result);

}  // namespace telemetry
