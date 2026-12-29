#include "main/probe.hpp"

#include <cassert>
#include <string>
#include <string_view>

namespace {
std::string calls;
sdmmc_card_t media{{62'500'000, 512}, 20'000, true, false};
esp_err_t clock_result{}, init_result{}, status_result{}, release_result{};

esp_err_t set_clock(int slot, std::uint32_t khz) {
    assert(slot == 17 && khz == 400);
    calls += 'C';
    return clock_result;
}

void reject(sense::Bus& bus, std::string_view step, esp_err_t code, std::string_view trace) {
    calls.clear();
    const auto result = sense::probe(bus);
    assert(!result && result.error().step == step && result.error().code == code);
    assert(calls == trace);
}

void accept(sense::Bus& bus) {
    calls.clear();
    const auto result = sense::probe(bus);
    assert(result && result->sectors == media.csd.capacity && result->sector_bytes == 512);
    assert(result->clock_khz == media.real_freq_khz && calls == "CISR");
}
}  // namespace

esp_err_t sdmmc_card_init(const sdmmc_host_t* bus, sdmmc_card_t* card) {
    assert(bus->slot == 17);
    calls += 'I';
    *card = media;  // Even failed initialization can leave plausible fields.
    return init_result;
}

esp_err_t sdmmc_get_status(sdmmc_card_t*) {
    calls += 'S';
    return status_result;
}

esp_err_t sdmmc_card_deinit(sdmmc_card_t* card) {
    calls += 'R';
    *card = {};
    return release_result;
}

int main() {
    sense::Bus bus = std::unexpected(sense::Failure{"attach", 1});
    reject(bus, "attach", 1, "");
    bus = sdmmc_host_t{17, 20'000, set_clock};

    init_result = 263;
    reject(bus, "init", 263, "CI");
    reject(bus, "init", 263, "CI");
    init_result = ESP_OK;
    accept(bus);
    clock_result = 2;
    reject(bus, "clock", 2, "C");
    clock_result = ESP_OK;
    status_result = 3;
    reject(bus, "status", 3, "CISR");
    status_result = ESP_OK;
    media.csd.capacity = 8'000'000;
    media.real_freq_khz = 10'000;
    accept(bus);

    const auto good = media;
    for (auto bad : {sdmmc_card_t{{0, 512}, 20'000, true, false},
                     sdmmc_card_t{{-1, 512}, 20'000, true, false},
                     sdmmc_card_t{{100, 0}, 20'000, true, false},
                     sdmmc_card_t{{100, 512}, 0, true, false},
                     sdmmc_card_t{{100, 512}, 20'001, true, false},
                     sdmmc_card_t{{100, 512}, 20'000, false, false},
                     sdmmc_card_t{{100, 512}, 20'000, true, true}}) {
        media = bad;
        reject(bus, "geometry", ESP_ERR_INVALID_RESPONSE, "CISR");
    }
    media = good;
    accept(bus);
    // A release error also takes priority over a failed status command.
    auto secondary = bus;
    status_result = 3;
    release_result = 4;
    reject(secondary, "release", 4, "CISR");
    status_result = ESP_OK;
    reject(bus, "release", 4, "CISR");
    release_result = ESP_OK;
    reject(bus, "release", 4, "");
}
