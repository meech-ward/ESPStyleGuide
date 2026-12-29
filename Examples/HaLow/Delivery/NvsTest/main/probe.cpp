#include "store.hpp"

#include <esp_private/partition_linux.h>
#include <esp_rom_crc.h>
#include <nvs.h>
#include <nvs_flash.h>

#include <array>
#include <cstdio>
#include <cstdlib>
#include <string_view>

namespace {

using delivery::Image;
constexpr auto previous = Image{1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12};
constexpr auto next = Image{42, 0, 0xffffffff, 91, 92, 93, 94, 95, 96, 97, 98, 99};

void require(bool condition) {
    if (!condition) {
        std::abort();
    }
}

void restart() {
    // Deinit closes all handles. Reopen the same bytes with a fresh NVS index.
    ESP_ERROR_CHECK(nvs_flash_deinit_partition("delivery"));
    ESP_ERROR_CHECK(delivery::open_store());
}

void interrupted(std::string_view phase, unsigned cut) {
    if (phase == "overwrite") {
        ESP_ERROR_CHECK(delivery::save(Image{}));
    }
    if (phase != "seed") {
        ESP_ERROR_CHECK(delivery::save(previous));
        restart();
        require(delivery::load() == previous);
    }
    esp_partition_fail_after(cut, ESP_PARTITION_FAIL_AFTER_MODE_WRITE);
    const auto status = delivery::save(next);
    esp_partition_fail_after(SIZE_MAX, ESP_PARTITION_FAIL_AFTER_MODE_WRITE);
    restart();
    const auto restored = delivery::load();
    restart();
    require(delivery::load() == restored);

    const bool missing = !restored && restored.error() == ESP_ERR_NVS_NOT_FOUND;
    const bool known = restored == previous && phase != "seed";
    const bool empty = missing && (phase == "seed" || phase == "single");
    require(restored == next || (status != ESP_OK && (known || empty)));
    if (known && phase != "single") {
        ESP_ERROR_CHECK(delivery::save(next));
        restart();
        require(delivery::load() == next);
    }
    std::printf("STORE %s cut=%u code=%d boot=%s\n", phase.data(), cut, status,
                missing ? "missing" : known ? "previous" : "next");
}

void rejected(const char* fault, esp_err_t expected) {
    esp_partition_clear_stats();
    const auto result = delivery::load();
    require(!result && result.error() == expected && esp_partition_get_write_ops() == 0
            && esp_partition_get_erase_ops() == 0);
    std::printf("STORE reject=%s code=%d\n", fault, expected);
    restart();
}

void rotate() {
    esp_partition_clear_stats();
    Image image = previous;
    for (unsigned i = 1; i <= 512; ++i) {
        image.front() = i;
        image.back() = ~i;
        ESP_ERROR_CHECK(delivery::save(image));
        if (i % 32 == 0) {
            restart();
            require(delivery::load() == image);
        }
    }
    require(esp_partition_get_erase_ops() > 0);
    std::printf("STORE rotate revisions=512 reopens=16 bytes=%zu erases=%zu\n",
                esp_partition_get_write_bytes(), esp_partition_get_erase_ops());
}

void controls() {
    rejected("missing", ESP_ERR_NVS_NOT_FOUND);
    ESP_ERROR_CHECK(delivery::save(previous));
    restart();
    // A new bench seed must supersede the existing run even without load().
    ESP_ERROR_CHECK(delivery::save(next));
    restart();
    require(delivery::load() == next);
    esp_partition_clear_stats();
    ESP_ERROR_CHECK(delivery::save(previous));
    std::printf("STORE overwrite bytes=%zu erases=%zu\n", esp_partition_get_write_bytes(),
                esp_partition_get_erase_ops());
    restart();
    require(delivery::load() == previous);

    // Remove an acknowledged revision entirely. The loader cannot tell
    // whether it ever existed. Recreate it for the malformed-record tests.
    nvs_handle_t raw{};
    ESP_ERROR_CHECK(nvs_open_from_partition("delivery", "state", NVS_READWRITE, &raw));
    ESP_ERROR_CHECK(nvs_erase_key(raw, "odd"));
    ESP_ERROR_CHECK(nvs_commit(raw));
    nvs_close(raw);
    restart();
    require(delivery::load() == next);
    std::puts("STORE deleted_newest restored=older");
    ESP_ERROR_CHECK(delivery::save(previous));
    restart();
    require(delivery::load() == previous);

    // Give NVS valid blobs with broken application records. Damage the older
    // copy so the test also rejects selecting a good slot over a bad one.
    std::array<std::uint32_t, 16> data{};
    ESP_ERROR_CHECK(nvs_open_from_partition("delivery", "state", NVS_READONLY, &raw));
    std::size_t size = sizeof(data);
    ESP_ERROR_CHECK(nvs_get_blob(raw, "even", data.data(), &size));
    nvs_close(raw);
    require(size == 60 && data[0] == 0x02564c44 && data[1] == 2);
    auto inject = [&](const char* name, std::size_t length, esp_err_t error) {
        ESP_ERROR_CHECK(nvs_open_from_partition("delivery", "state", NVS_READWRITE, &raw));
        ESP_ERROR_CHECK(nvs_set_blob(raw, "even", data.data(), length));
        ESP_ERROR_CHECK(nvs_commit(raw));
        nvs_close(raw);
        restart();
        rejected(name, error);
    };
    inject("short", size - 1, ESP_ERR_INVALID_SIZE);
    inject("long", size + 1, ESP_ERR_NVS_INVALID_LENGTH);
    data[0] ^= 1U << 24;
    inject("version", size, ESP_ERR_INVALID_VERSION);
    data[0] ^= 1U << 24;
    data[13] ^= 1;
    inject("payload", size, ESP_ERR_INVALID_CRC);
    data[13] ^= 1;
    data[14] ^= 1;
    inject("checksum", size, ESP_ERR_INVALID_CRC);
    for (const auto rev : {0u, 3u, 6u}) {
        data[1] = rev;
        data[14] = esp_rom_crc32_le(0, reinterpret_cast<const std::uint8_t*>(data.data()), 56);
        inject(rev == 0 ? "zero" : rev == 3 ? "parity" : "gap", size, ESP_ERR_INVALID_STATE);
    }
    ESP_ERROR_CHECK(nvs_open_from_partition("delivery", "state", NVS_READWRITE, &raw));
    ESP_ERROR_CHECK(nvs_set_u32(raw, "even", 1));
    ESP_ERROR_CHECK(nvs_commit(raw));
    nvs_close(raw);
    restart();
    rejected("type", ESP_ERR_NVS_TYPE_MISMATCH);
}

}  // namespace

extern "C" void app_main() {
    auto* config = esp_partition_get_file_mmap_ctrl_input();
    require(config->flash_file_name[0] == '\0');
    config->remove_dump = true;
    ESP_ERROR_CHECK(delivery::open_store());
    const auto* phase = std::getenv("DELIVERY_PHASE");
    if (!phase) {
        controls();
    } else if (std::string_view{phase} == "rotate") {
        rotate();
    } else {
        const auto* cut = std::getenv("DELIVERY_CUT");
        require(cut != nullptr);
        interrupted(phase, std::atoi(cut));
    }
    ESP_ERROR_CHECK(nvs_flash_deinit_partition("delivery"));
    ESP_ERROR_CHECK(esp_partition_file_munmap());
    std::fflush(stdout);
    std::_Exit(0);
}
