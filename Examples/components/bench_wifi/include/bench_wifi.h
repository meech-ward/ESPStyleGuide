#pragma once
#include <esp_err.h>
#include <cstdint>

// One call from app_main. Owns the default event loop and USB console until reset.
// Waits for private USB provisioning and the first DHCP lease.
[[nodiscard]] esp_err_t bench_wifi_start(void);

// For services that should run before Wi-Fi provisioning, replace start()
// with these two calls in order, once each on app_main. Init owns USB,
// NVS, the default event loop, station driver and event registrations.
// Start independent services such as BLE here. Join reads the private USB
// credentials, starts Wi-Fi and waits for the first lease. Keep USB input
// exclusive to this component. A startup error ends the attempt until reset.
[[nodiscard]] esp_err_t bench_wifi_init_station();
// Optional synchronous notice on app_main before each USB provisioning prompt.
// Print public status only. Do not wait for input or block provisioning.
[[nodiscard]] esp_err_t bench_wifi_join(void (*on_ready)() = nullptr);

// Network byte order. Zero until the operator supplies a source over USB.
[[nodiscard]] std::uint32_t bench_wifi_source();
// True once the station has reported an IPv4 address after association,
// until the next disconnect event. This does not check peer reachability.
[[nodiscard]] bool bench_wifi_online() noexcept;

// Sample before reading SOURCE. An odd value means a change is underway.
// Use the address only if the generation is even and still matches. A
// changed SOURCE or observed station disconnect invalidates prior samples.
[[nodiscard]] std::uint32_t bench_wifi_generation() noexcept;

// Alternative to station mode on the C6. Private two-client AP, no upstream.
[[nodiscard]] esp_err_t bench_wifi_ap();
