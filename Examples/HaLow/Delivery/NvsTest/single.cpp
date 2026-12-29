#include "store.hpp"

#include <esp_rom_crc.h>
#include <nvs.h>
#include <nvs_flash.h>

#include <bit>
#include <cstddef>

namespace delivery {
namespace {

constexpr auto partition = "delivery";
constexpr auto key = "image";
constexpr std::uint32_t format = 0x01564c44;  // "DLV" and version 1
nvs_handle_t handle{};

struct Record {
    std::uint32_t tag;
    Image image;
    std::uint32_t crc;
};

static_assert(std::endian::native == std::endian::little && sizeof(Record) == 56);

std::uint32_t checksum(const Record& record) {
    return esp_rom_crc32_le(0, reinterpret_cast<const std::uint8_t*>(&record), offsetof(Record, crc));
}

}  // namespace

esp_err_t open_store() {
    if (const auto status = nvs_flash_init_partition(partition); status != ESP_OK) {
        return status;
    }
    return nvs_open_from_partition(partition, "state", NVS_READWRITE, &handle);
}

std::expected<Image, esp_err_t> load() {
    Record record{};
    std::size_t size = sizeof(record);
    if (const auto status = nvs_get_blob(handle, key, &record, &size); status != ESP_OK) {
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
    return record.image;
}

esp_err_t save(const Image& image) {
    Record record{format, image, 0};
    record.crc = checksum(record);
    // A setter or commit error can leave either image durable. Never retry
    // from RAM without first recovering the partition on the next boot.
    if (const auto status = nvs_set_blob(handle, key, &record, sizeof(record)); status != ESP_OK) {
        return status;
    }
    return nvs_commit(handle);
}

}  // namespace delivery
