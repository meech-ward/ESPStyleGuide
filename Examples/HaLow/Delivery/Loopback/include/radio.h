#pragma once

#define BENCH_STATION_ADDRESS "127.0.0.1"
#define BENCH_AP_ADDRESS "127.0.0.1"

inline bool radio_ready() { return true; }
inline const char* radio_address() { return BENCH_AP_ADDRESS; }
