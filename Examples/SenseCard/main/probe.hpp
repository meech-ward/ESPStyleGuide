#pragma once

#include <sdmmc_cmd.h>
#include <expected>

namespace sense {

struct Geometry {
    int sectors;
    int sector_bytes;
    int clock_khz;
};

struct Failure {
    const char* step;
    esp_err_t code;
};

using Bus = std::expected<sdmmc_host_t, Failure>;

// The console owns the SPI bus and device until reset. A CHECK owns only
// its own card descriptor. Never answer from an earlier successful one.
[[nodiscard]] inline std::expected<Geometry, Failure> probe(Bus& bus) {
    if (!bus) {
        return std::unexpected(bus.error());
    }
    // A previous init may have switched the controller to the transfer rate.
    const auto clock = bus->set_card_clk(bus->slot, SDMMC_FREQ_PROBING);
    if (clock != ESP_OK) {
        return std::unexpected(Failure{"clock", clock});
    }

    sdmmc_card_t card{};
    const auto init = sdmmc_card_init(&*bus, &card);
    if (init != ESP_OK) {
        return std::unexpected(Failure{"init", init});
    }

    const auto status = sdmmc_get_status(&card);
    const Geometry info{card.csd.capacity, card.csd.sector_size, card.real_freq_khz};
    const bool sd = card.is_mem && !card.is_mmc;
    const auto release = sdmmc_card_deinit(&card);
    if (release != ESP_OK) {
        // A failed release takes priority. Stop touching this bus until reset.
        bus = std::unexpected(Failure{"release", release});
        return std::unexpected(bus.error());
    }
    if (status != ESP_OK) {
        return std::unexpected(Failure{"status", status});
    }
    if (!sd || info.sectors <= 0 || info.sector_bytes != 512 ||
        info.clock_khz <= 0 || info.clock_khz > bus->max_freq_khz) {
        return std::unexpected(Failure{"geometry", ESP_ERR_INVALID_RESPONSE});
    }
    return info;
}

}  // namespace sense
