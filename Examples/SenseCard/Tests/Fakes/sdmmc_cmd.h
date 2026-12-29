#pragma once

#include <cstdint>

// The host check models the calls the probe can make. No sector or file API.
using esp_err_t = int;
constexpr esp_err_t ESP_OK = 0;
constexpr esp_err_t ESP_ERR_INVALID_RESPONSE = 264;
constexpr int SDMMC_FREQ_PROBING = 400;

struct sdmmc_host_t {
    int slot;
    int max_freq_khz;
    esp_err_t (*set_card_clk)(int, std::uint32_t);
};

struct sdmmc_card_t {
    struct {
        int capacity;
        int sector_size;
    } csd;
    int real_freq_khz;
    bool is_mem;
    bool is_mmc;
};

esp_err_t sdmmc_card_init(const sdmmc_host_t*, sdmmc_card_t*);
esp_err_t sdmmc_get_status(sdmmc_card_t*);
esp_err_t sdmmc_card_deinit(sdmmc_card_t*);
