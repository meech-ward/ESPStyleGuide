#include "sense_check.hpp"

#include <driver/i2s_pdm.h>
#include <esp_timer.h>

#include <algorithm>
#include <array>
#include <cinttypes>
#include <cmath>
#include <cstdio>

namespace {

constexpr unsigned sample_rate = 16'000;
constexpr unsigned block_samples = sample_rate / 50;  // 20 ms of mono PCM
constexpr unsigned warmup_blocks = 5;
constexpr unsigned measured_blocks = sample_rate / block_samples;

[[nodiscard]] esp_err_t measure(i2s_chan_handle_t rx) {
    std::array<std::int16_t, block_samples> pcm{};
    std::int16_t low = INT16_MAX;
    std::int16_t high = INT16_MIN;
    std::int64_t sum = 0;
    std::int64_t squares = 0;
    unsigned clips = 0;
    unsigned samples = 0;
    auto start = esp_timer_get_time();
    for (unsigned block = 0; block < warmup_blocks + measured_blocks; ++block) {
        // Exclude microphone startup and PDM filter settling from the level check.
        if (block == warmup_blocks) {
            start = esp_timer_get_time();
        }
        std::size_t bytes = 0;
        const auto status = i2s_channel_read(rx, pcm.data(), sizeof(pcm), &bytes, 100);
        if (status != ESP_OK || bytes != sizeof(pcm)) {
            std::printf("MIC block=%u samples=%u partial_bytes=%zu timeouts=%d elapsed_us=%" PRId64 "\n",
                        block, samples, bytes, status == ESP_ERR_TIMEOUT, esp_timer_get_time() - start);
            return status == ESP_OK ? ESP_ERR_INVALID_SIZE : status;
        }
        if (block < warmup_blocks) {
            continue;
        }
        for (const auto sample : pcm) {
            low = std::min(low, sample);
            high = std::max(high, sample);
            clips += sample == INT16_MIN || sample == INT16_MAX;
            sum += sample;
            squares += sample * sample;
        }
        samples += block_samples;
    }
    const auto elapsed = esp_timer_get_time() - start;
    // Remove the DC component before rounding. The 16,000-sample window fits in int64_t.
    const auto ac_rms = std::sqrt(static_cast<float>(samples * squares - sum * sum)) / samples;
    std::printf("MIC rate_hz=%u samples=%u elapsed_us=%" PRId64
                " min=%d max=%d ac_rms=%.1f clips=%u timeouts=0\n",
                sample_rate, samples, elapsed, low, high, static_cast<double>(ac_rms), clips);
    return low == high || clips == samples ? ESP_ERR_INVALID_RESPONSE : ESP_OK;
}

}  // namespace

esp_err_t check_microphone() {
    i2s_chan_config_t channel = I2S_CHANNEL_DEFAULT_CONFIG(I2S_NUM_0, I2S_ROLE_MASTER);
    channel.dma_frame_num = block_samples;
    const i2s_pdm_rx_config_t config{
        .clk_cfg = I2S_PDM_RX_CLK_DEFAULT_CONFIG(sample_rate),
        .slot_cfg = I2S_PDM_RX_SLOT_PCM_FMT_DEFAULT_CONFIG(I2S_DATA_BIT_WIDTH_16BIT, I2S_SLOT_MODE_MONO),
        .gpio_cfg = {.clk = GPIO_NUM_42, .din = GPIO_NUM_41, .invert_flags = {}},
    };
    i2s_chan_handle_t rx{};
    auto status = i2s_new_channel(&channel, nullptr, &rx);
    if (status != ESP_OK) {
        return status;
    }
    status = i2s_channel_init_pdm_rx_mode(rx, &config);
    if (status == ESP_OK) {
        status = i2s_channel_enable(rx);
    }
    if (status == ESP_OK) {
        status = measure(rx);
        const auto stopped = i2s_channel_disable(rx);
        if (stopped != ESP_OK) {
            std::printf("MIC disable=%s\n", esp_err_to_name(stopped));
            if (status == ESP_OK) {
                status = stopped;
            }
        }
    }
    const auto removed = i2s_del_channel(rx);
    if (removed != ESP_OK) {
        std::printf("MIC delete=%s\n", esp_err_to_name(removed));
    }
    return status == ESP_OK ? removed : status;
}
