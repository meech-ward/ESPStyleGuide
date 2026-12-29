// Each process runs one monitor over a temporary mapped flash image.
#include "settings.hpp"

#include <esp_partition.h>
#include <esp_private/partition_linux.h>
#include <nvs.h>
#include <nvs_flash.h>
#include <spi_flash_mmap.h>

#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <source_location>
#include <string_view>

namespace {
using room::Outcome;
using room::Warning;

void require(bool ok, std::source_location site = std::source_location::current()) {
    if (!ok) {
        std::fprintf(stderr, "NVS check failed at %s:%u\n", site.file_name(), site.line());
        std::_Exit(1);
    }
}

void run(room::Service& service, unsigned cut, int second, int follow) {
    const auto original = service.snapshot();
    require(original.limit == 1200 && !original.from_default && original.revision == 1);
    (void)service.record(5000, 1300, 18000, 45000);
    (void)service.record(10000, 1300, 18000, 45000);
    require(service.snapshot().warning(10000) == Warning::active);

    auto limited_edit = [&](unsigned words, std::uint16_t ppm) {
        const auto prior = service.snapshot();
        esp_partition_fail_after(words, ESP_PARTITION_FAIL_AFTER_MODE_WRITE);
        const auto result = service.edit(prior.boot, prior.revision, ppm);
        esp_partition_fail_after(SIZE_MAX, ESP_PARTITION_FAIL_AFTER_MODE_WRITE);
        const auto s = service.snapshot();
        require(result == Outcome::saved || result == Outcome::uncertain || result == Outcome::failed);
        require(s.latest == result && s.revision == prior.revision + (result != Outcome::failed));
        const bool saved = result == Outcome::saved;
        require(s.uncertain == !saved && (s.storage_error == ESP_OK) == saved);
        require(s.limit == (saved ? ppm : 1200) && s.streak == (saved ? 0 : 2));
        require(s.warning(10000) == (saved ? Warning::awaiting : Warning::active));
        return s;
    };
    const auto first = limited_edit(cut, 900);
    require(first.revision == 2);
    const auto writes = esp_partition_get_write_ops();
    const auto erases = esp_partition_get_erase_ops();
    require(service.edit(first.boot, 1, 1200) == Outcome::conflict);
    require(service.edit(first.boot, 2, 399) == Outcome::rejected);
    const auto rejected = service.snapshot();
    require(rejected.revision == first.revision && rejected.uncertain == first.uncertain);
    require(rejected.limit == first.limit && rejected.storage_error == first.storage_error);
    require(esp_partition_get_write_ops() == writes && esp_partition_get_erase_ops() == erases);

    const auto last = second < 0 ? first : limited_edit(second, 1400);
    if (follow >= 0) {
        require(service.edit(last.boot, last.revision, follow) == Outcome::saved);
        const auto s = service.snapshot();
        require(s.revision == last.revision + 1 && !s.uncertain && !s.storage_error);
        require(s.limit == follow && s.streak == (last.limit == follow ? last.streak : 0));
        const auto expected = follow == 0 ? Warning::disabled
                            : last.limit == follow ? last.warning(10000) : Warning::awaiting;
        require(s.warning(10000) == expected);
    }
    std::printf("NVS first=%s code=%d result=%s status=%d live=%u revision=%u warning=%s\n",
                room::label(first.latest), first.storage_error, room::label(last.latest),
                last.storage_error, unsigned(*last.limit), unsigned(last.revision),
                room::label(last.warning(10000)));
}
}  // namespace

extern "C" void app_main() {
    const auto* trial = std::getenv("ROOM_TRIAL");
    require(trial);
    const std::string_view mode{trial};
    auto* config = esp_partition_get_file_mmap_ctrl_input();
    constexpr char image[] = "flash.bin";
    static_assert(sizeof(image) <= sizeof(config->flash_file_name));
    std::memcpy(config->flash_file_name, image, sizeof(image));
    ESP_ERROR_CHECK(nvs_flash_init());
    nvs_handle_t shared{};
    ESP_ERROR_CHECK(nvs_open("monitor", mode == "seed" ? NVS_READWRITE : NVS_READONLY, &shared));
    if (mode == "seed") {
        ESP_ERROR_CHECK(nvs_set_u16(shared, "limit", 1777));
        ESP_ERROR_CHECK(nvs_commit(shared));
    }

    const bool bad_type = mode == "type";
    const bool malformed = bad_type || mode == "value";
    if (malformed) {
        ESP_ERROR_CHECK(nvs_flash_init_partition("room_cfg"));
        nvs_handle_t own{};
        ESP_ERROR_CHECK(nvs_open_from_partition("room_cfg", "monitor", NVS_READWRITE, &own));
        ESP_ERROR_CHECK(nvs_erase_key(own, "limit"));
        ESP_ERROR_CHECK(bad_type ? nvs_set_str(own, "limit", "900") : nvs_set_u16(own, "limit", 399));
        ESP_ERROR_CHECK(nvs_commit(own));
        nvs_close(own);
        ESP_ERROR_CHECK(nvs_flash_deinit_partition("room_cfg"));
    }

    room::Settings settings;
    room::Service service{mode == "read" ? 3u : 2u, settings};
    const auto initial = service.snapshot();
    require(initial.revision == 1 && !initial.reading && initial.latest == Outcome::none);
    if (!malformed) {
        require(!initial.storage_error && !initial.uncertain && initial.limit);
    }
    if (malformed) {
        require(initial.uncertain && !initial.limit && !initial.from_default);
        require(initial.storage_error == (bad_type ? ESP_ERR_NVS_TYPE_MISMATCH : ESP_ERR_INVALID_STATE));
        require(service.edit(initial.boot, 1, 888) == Outcome::saved);
        const auto corrected = service.snapshot();
        require(!corrected.uncertain && !corrected.storage_error && corrected.limit == 888);
        std::printf("NVS repaired=%s status=%d\n", trial, initial.storage_error);
    } else if (mode == "seed") {
        require(initial.from_default && initial.limit == 1000);
        require(service.edit(initial.boot, 1, 1200) == Outcome::saved);
        std::puts("NVS seeded=1200");
    } else if (mode == "read") {
        require(!initial.from_default && !initial.streak);
        require(service.edit(2, 1, 1200) == Outcome::conflict);
        std::printf("NVS restored=%u\n", unsigned(*initial.limit));
    } else {
        unsigned cut{};
        int second{}, follow{};
        require(std::sscanf(trial, "%u %d %d", &cut, &second, &follow) == 3);
        run(service, cut, second, follow);
    }
    std::uint16_t value{};
    ESP_ERROR_CHECK(nvs_get_u16(shared, "limit", &value));
    require(value == 1777);
    // No NVS deinit or extra commit. The next process opens this exact image.
    std::fflush(stdout);
    std::_Exit(0);
}
