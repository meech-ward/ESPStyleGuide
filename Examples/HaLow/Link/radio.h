#pragma once

#include <esp_err.h>
#include <stdbool.h>

#ifdef __cplusplus
extern "C" {
#endif

// One radio per boot. No network starts until explicit USB provisioning.
esp_err_t radio_boot(void);
int radio_enable(const char *ssid, const char *password);
bool radio_ready(void);
const char *radio_address(void);

#define BENCH_AP_ADDRESS "192.0.2.1"
#define BENCH_STATION_ADDRESS "192.0.2.2"

#ifdef __cplusplus
}
#endif
