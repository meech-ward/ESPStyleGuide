#include "capture.hpp"

#include <driver/i2s_pdm.h>
#include <esp_timer.h>
#include <freertos/task.h>

#include <algorithm>
#include <cstdio>

namespace {
// The S3 PSRAM build lacks the lock-free atomic_uint guarantee. Use the IDF
// ISR critical section for this one counter, wholly separate from the FIFO.
portMUX_TYPE dma_lock = portMUX_INITIALIZER_UNLOCKED;
unsigned dma_overflows{};

unsigned take_overflows() {
    portENTER_CRITICAL(&dma_lock);
    const auto total = dma_overflows;
    dma_overflows = 0;
    portEXIT_CRITICAL(&dma_lock);
    return total;
}

bool IRAM_ATTR on_overflow(i2s_chan_handle_t, i2s_event_data_t*, void*) {
    portENTER_CRITICAL_ISR(&dma_lock);
    ++dma_overflows;
    portEXIT_CRITICAL_ISR(&dma_lock);
    return false;
}

// Fixed 1 kHz sine. No microphone sample ever enters this buffer.
[[nodiscard]] constexpr Tone test_tone() {
    constexpr std::array<std::int16_t, 16> cycle{
        0, 1531, 2828, 3696, 4000, 3696, 2828, 1531,
        0, -1531, -2828, -3696, -4000, -3696, -2828, -1531,
    };
    Tone result{};
    for (unsigned i = 0; i < block_samples; ++i) {
        result.pcm[i] = cycle[i % cycle.size()];
    }
    return result;
}

[[nodiscard]] esp_err_t read_blocks(Streams& streams, i2s_chan_handle_t rx) {
    auto& report = streams.audio;
    std::array<std::int16_t, block_samples> local{};
    auto outgoing = test_tone();
    int low = INT16_MAX;
    int high = INT16_MIN;
    std::int64_t start{};
    constexpr unsigned warmup = 5;
    for (unsigned i = 0; i < warmup + block_count * streams.batches && !streams.cancel; ++i) {
        if (i == warmup) {
            start = esp_timer_get_time();
        }
        std::size_t bytes{};
        const auto status = i2s_channel_read(rx, local.data(), sizeof(local), &bytes, 150);
        if (status != ESP_OK || bytes != sizeof(local)) {
            return status == ESP_OK ? ESP_ERR_INVALID_SIZE : status;
        }
        if (i < warmup) {
            continue;
        }
        outgoing.captured_us = esp_timer_get_time();
        outgoing.sequence = report.captured++;
        if (xQueueSend(streams.tones, &outgoing, 0) != pdTRUE) {
            ++report.dropped;
        }
        for (const int sample : local) {
            low = std::min(low, sample);
            high = std::max(high, sample);
        }
    }
    if (report.captured) {
        report.elapsed_us = esp_timer_get_time() - start;
        std::printf("MIC local_min=%d local_max=%d samples=%u\n", low, high,
                    report.captured * block_samples);
    }
    return low == high ? ESP_ERR_INVALID_RESPONSE : ESP_OK;
}

[[nodiscard]] esp_err_t measure(Streams& streams) {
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
        take_overflows();
        i2s_event_callbacks_t callbacks{};
        callbacks.on_recv_q_ovf = on_overflow;
        status = i2s_channel_register_event_callback(rx, &callbacks, nullptr);
    }
    if (status == ESP_OK) {
        status = i2s_channel_enable(rx);
    }
    if (status == ESP_OK) {
        status = read_blocks(streams, rx);
        const auto stopped = i2s_channel_disable(rx);
        streams.audio.dma_overflows = take_overflows();
        if (status == ESP_OK) {
            status = stopped;
        }
    }
    const auto removed = i2s_del_channel(rx);
    return status == ESP_OK ? removed : status;
}
}  // namespace

void microphone_task(void* argument) {
    auto& streams = *static_cast<Streams*>(argument);
    while (true) {
        ulTaskNotifyTake(pdTRUE, portMAX_DELAY);
        streams.audio.status = measure(streams);
        streams.audio.stack_left = uxTaskGetStackHighWaterMark(nullptr);
        streams.audio_done = true;
    }
}
