#pragma once

#include <cstddef>
#include <cstdint>

constexpr int ESP_OK = 0;
constexpr int ESP_PARTITION_TYPE_DATA = 1;
using esp_partition_subtype_t = int;

struct esp_partition_t {
    std::uint32_t size;
    std::uint32_t erase_size;
    bool encrypted{};
    std::uint32_t address{0x320000};
    bool readonly{};
};

const esp_partition_t* esp_partition_find_first(int, int, const char*);
int esp_partition_read(const esp_partition_t*, std::size_t, void*, std::size_t);
int esp_partition_write(const esp_partition_t*, std::size_t, const void*, std::size_t);
int esp_partition_erase_range(const esp_partition_t*, std::size_t, std::size_t);
