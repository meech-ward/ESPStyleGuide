#include "store.hpp"

#include <esp_rom_crc.h>
#include <nvs.h>
#include <nvs_flash.h>

#include <algorithm>
#include <bit>
#include <cstddef>
#include <limits>

namespace delivery {
namespace {

constexpr auto partition = "delivery";
constexpr std::array keys{"odd", "even"};
constexpr std::uint32_t format = 0x02564c44;  // "DLV" and version 2
nvs_handle_t handle{};
std::uint32_t revision{};

struct Record {
    std::uint32_t tag;
    std::uint32_t revision;
    Image image;
    std::uint32_t crc;
};

static_assert(std::endian::native == std::endian::little && sizeof(Record) == 60);

std::uint32_t checksum(const Record& record) {
    return esp_rom_crc32_le(0, reinterpret_cast<const std::uint8_t*>(&record), offsetof(Record, crc));
}

// Only an absent key is an empty slot. Never skip a malformed record, even
// if the other slot is readable. Zero means neither slot has been written.
std::expected<Record, esp_err_t> latest() {
    Record newest{};
    for (std::size_t slot = 0; slot < keys.size(); ++slot) {
        nvs_type_t type{};
        const auto found = nvs_find_key(handle, keys[slot], &type);
        if (found == ESP_ERR_NVS_NOT_FOUND) {
            continue;
        }
        if (found != ESP_OK) {
            return std::unexpected(found);
        }
        if (type != NVS_TYPE_BLOB) {
            return std::unexpected(ESP_ERR_NVS_TYPE_MISMATCH);
        }
        Record record{};
        std::size_t size = sizeof(record);
        if (const auto status = nvs_get_blob(handle, keys[slot], &record, &size); status != ESP_OK) {
            return std::unexpected(status);
        }
        if (size != sizeof(record)) {
            return std::unexpected(ESP_ERR_INVALID_SIZE);
        }
        if (record.tag != format) {
            return std::unexpected(ESP_ERR_INVALID_VERSION);
        }
        if (record.crc != checksum(record)) {
            return std::unexpected(ESP_ERR_INVALID_CRC);
        }
        const auto current = record.revision;
        if (!current || (current - 1) % keys.size() != slot) {
            return std::unexpected(ESP_ERR_INVALID_STATE);
        }
        if (newest.revision && std::max(newest.revision, current) - std::min(newest.revision, current) != 1) {
            return std::unexpected(ESP_ERR_INVALID_STATE);
        }
        if (current > newest.revision) {
            newest = record;
        }
    }
    return newest;
}

}  // namespace

esp_err_t open_store() {
    revision = 0;
    if (const auto status = nvs_flash_init_partition(partition); status != ESP_OK) {
        return status;
    }
    return nvs_open_from_partition(partition, "state", NVS_READWRITE, &handle);
}

std::expected<Image, esp_err_t> load() {
    const auto saved = latest();
    if (!saved) {
        return std::unexpected(saved.error());
    }
    if (!saved->revision) {
        return std::unexpected(ESP_ERR_NVS_NOT_FOUND);
    }
    revision = saved->revision;
    return saved->image;
}

esp_err_t save(const Image& image) {
    // A fresh bench seed may replace a previous run. Advance its revision too.
    if (!revision) {
        const auto saved = latest();
        if (!saved) {
            return saved.error();
        }
        revision = saved->revision;
    }
    if (revision == std::numeric_limits<std::uint32_t>::max()) {
        return ESP_ERR_INVALID_STATE;
    }

    // Never overwrite the active copy. A setter or commit error leaves
    // durability uncertain, so the owner must stop until the next boot.
    Record record{format, revision + 1, image, 0};
    record.crc = checksum(record);
    const auto key = keys[revision % keys.size()];
    if (const auto status = nvs_set_blob(handle, key, &record, sizeof(record)); status != ESP_OK) {
        return status;
    }
    if (const auto status = nvs_commit(handle); status != ESP_OK) {
        return status;
    }
    revision = record.revision;
    return ESP_OK;
}

}  // namespace delivery
