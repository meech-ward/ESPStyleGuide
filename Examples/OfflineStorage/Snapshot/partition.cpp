#include "partition.hpp"

#include <esp_partition.h>

#include <algorithm>
#include <cstring>
#include <string_view>

namespace {
using snapshot::image;
constexpr esp_partition_t partition{0x320000, image.size(), 4096, false, false};

bool fits(const esp_partition_t* part, std::size_t offset, std::size_t size) {
    return part == &partition && offset <= image.size() && size <= image.size() - offset;
}
}  // namespace

const esp_partition_t* esp_partition_find_first(int type, int subtype, const char* label) {
    if (type != ESP_PARTITION_TYPE_DATA || subtype != 0x40 || !label || std::string_view{label} != "outbox") {
        return nullptr;
    }
    return &partition;
}

int esp_partition_read(const esp_partition_t* part, std::size_t offset, void* out, std::size_t size) {
    if (!fits(part, offset, size)) {
        return -1;
    }
    std::memcpy(out, image.data() + offset, size);
    return ESP_OK;
}

int esp_partition_write(const esp_partition_t* part, std::size_t offset, const void* in, std::size_t size) {
    if (!fits(part, offset, size)) {
        return -1;
    }
    auto* first = image.data() + offset;
    if (!std::all_of(first, first + size, [](auto byte) { return byte == 0xff; })) {
        return -1;
    }
    std::memcpy(first, in, size);
    return ESP_OK;
}

int esp_partition_erase_range(const esp_partition_t* part, std::size_t offset, std::size_t size) {
    if (!fits(part, offset, size) || offset % part->erase_size || size != part->erase_size) {
        return -1;
    }
    std::fill_n(image.data() + offset, size, 0xff);
    return ESP_OK;
}
