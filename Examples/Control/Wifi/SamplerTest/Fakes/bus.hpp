#pragma once

#include <driver/i2c_master.h>
#include <esp_timer.h>
#include <freertos/task.h>

namespace sensor_bus {

// The C driver, the C++ reader and the sampler share one virtual 100 Hz clock.
inline TickType_t ticks{};
inline TickType_t ready_at{};
inline unsigned command{};
inline unsigned published{};
inline unsigned opened{};
inline unsigned starts{};
inline bool present = true;
inline bool measuring{};
inline bool stalled{};
inline bool corrupt_and_unplug{};
enum class Fault { none, bus, add, allocation, start, remove, release };
inline Fault fault{};
inline i2c_master_bus_handle_t bus{};
inline i2c_master_dev_handle_t device{};
inline void* context{};

// One process per coexist-nack scenario, just as each trial needs a new boot.
inline unsigned target = 0x62;
inline int spare_probe = ESP_ERR_NOT_FOUND;
inline bool fail_change{};
inline unsigned probes{}, changes{}, missed{};
inline bool retry_stop{};

// Called after the virtual clock advances, if a fixture needs to inspect
// the application between two device operations.
inline void (*after_delay)(TickType_t){};

}  // namespace sensor_bus
