#include "capture.hpp"

#include <driver/i2s_pdm.h>
#include <esp_camera.h>
#include <esp_heap_caps.h>
#include <esp_psram.h>
#include <esp_timer.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>

#include <array>
#include <cinttypes>
#include <cstdio>
#include <cstring>
#include <utility>

namespace capture {
namespace {

constexpr unsigned preview_bytes = 16 * 1024;
constexpr unsigned sample_rate = 16'000;
constexpr unsigned block_samples = sample_rate / 50;
constexpr std::int64_t fresh_us = 250'000;

struct Preview {
    std::uint8_t* data{};
    std::size_t size{};
    std::int64_t started_us{};
};

struct Counts {
    std::int64_t started_us{};
    unsigned pending_in{};
    unsigned captured{};
    unsigned replaced{};
    unsigned stale{};
    unsigned taken{};
    unsigned released{};
    unsigned samples{};
    unsigned nonzero{};
    unsigned varying{};
    unsigned dma_overflows{};
};

// Three distinct PSRAM slots rotate between the camera, mailbox and sender.
// This lock covers only descriptor swaps and counters. No pixels, PCM, I/O
// or heap operations inside it. The overflow ISR uses the ISR variant.
portMUX_TYPE lock = portMUX_INITIALIZER_UNLOCKED;
Preview writing, pending, held;
Counts counts;
esp_err_t camera_status{};
esp_err_t mic_status{};
TaskHandle_t camera_task{};
TaskHandle_t mic_task{};

[[nodiscard]] camera_config_t sense_camera() {
    camera_config_t config{};
    config.pin_pwdn = -1;
    config.pin_reset = -1;
    config.pin_xclk = 10;
    config.pin_sccb_sda = 40;
    config.pin_sccb_scl = 39;
    config.pin_d0 = 15;
    config.pin_d1 = 17;
    config.pin_d2 = 18;
    config.pin_d3 = 16;
    config.pin_d4 = 14;
    config.pin_d5 = 12;
    config.pin_d6 = 11;
    config.pin_d7 = 48;
    config.pin_vsync = 38;
    config.pin_href = 47;
    config.pin_pclk = 13;
    config.xclk_freq_hz = 20'000'000;
    config.ledc_timer = LEDC_TIMER_0;
    config.ledc_channel = LEDC_CHANNEL_0;
    config.pixel_format = PIXFORMAT_JPEG;
    config.frame_size = FRAMESIZE_QVGA;
    config.jpeg_quality = 12;
    config.fb_count = 1;
    config.fb_location = CAMERA_FB_IN_PSRAM;
    config.grab_mode = CAMERA_GRAB_WHEN_EMPTY;
    config.jpeg_buffer_size = 64 * 1024;
    return config;
}

// esp32-camera 2.2.0 caches the requested value before the SCCB write.
// Read OV2640 bank 1 COM7 directly and reject a failed all-ones read.
[[nodiscard]] bool bars_active(sensor_t& sensor) {
    const int com7 = sensor.get_reg(&sensor, 0x112, 0xff);
    return com7 > 0 && com7 < 0xff && (com7 & 0x02) != 0;
}

[[nodiscard]] bool valid_jpeg(const camera_fb_t& fb) {
    return fb.format == PIXFORMAT_JPEG && fb.width == 320 && fb.height == 240 &&
           fb.buf && fb.len >= 4 && fb.len <= preview_bytes &&
           fb.buf[0] == 0xff && fb.buf[1] == 0xd8 &&
           fb.buf[fb.len - 2] == 0xff && fb.buf[fb.len - 1] == 0xd9;
}

[[nodiscard]] esp_err_t publish(sensor_t& sensor) {
    auto* fb = esp_camera_fb_get();
    if (!fb) {
        return ESP_ERR_TIMEOUT;
    }
    if (!bars_active(sensor) || !valid_jpeg(*fb)) {
        esp_camera_fb_return(fb);
        return ESP_ERR_INVALID_RESPONSE;
    }
    writing.started_us = fb->timestamp.tv_sec * 1'000'000LL + fb->timestamp.tv_usec;
    writing.size = fb->len;
    std::memcpy(writing.data, fb->buf, fb->len);
    esp_camera_fb_return(fb);

    portENTER_CRITICAL(&lock);
    ++counts.captured;
    counts.replaced += pending.size != 0;
    std::swap(writing, pending);
    portEXIT_CRITICAL(&lock);
    return ESP_OK;
}

[[nodiscard]] esp_err_t prime_camera(sensor_t* sensor) {
    if (!sensor || sensor->id.PID != OV2640_PID || !sensor->set_colorbar || !sensor->get_reg ||
        sensor->set_colorbar(sensor, 1) != 0 || !bars_active(*sensor)) {
        return ESP_ERR_NOT_SUPPORTED;
    }
    // Discard the entire startup pipeline. Each driver grab can block up to 4 s.
    const auto deadline = esp_timer_get_time() + 1'000'000;
    for (int i = 0; i < 4; ++i) {
        auto* fb = esp_camera_fb_get();
        if (!fb) {
            return ESP_ERR_TIMEOUT;
        }
        esp_camera_fb_return(fb);
        if (esp_timer_get_time() >= deadline) {
            return ESP_ERR_TIMEOUT;
        }
    }
    return publish(*sensor);
}

void camera_worker(void* argument) {
    auto& sensor = *static_cast<sensor_t*>(argument);
    for (;;) {
        const auto status = publish(sensor);
        if (status != ESP_OK) {
            portENTER_CRITICAL(&lock);
            camera_status = status;
            counts.stale += pending.size != 0;
            pending.size = 0;
            portEXIT_CRITICAL(&lock);
            vTaskSuspend(nullptr);
        }
    }
}

bool IRAM_ATTR on_overflow(i2s_chan_handle_t, i2s_event_data_t*, void*) {
    portENTER_CRITICAL_ISR(&lock);
    ++counts.dma_overflows;
    portEXIT_CRITICAL_ISR(&lock);
    return false;
}

void mic_worker(void* argument) {
    const auto rx = static_cast<i2s_chan_handle_t>(argument);
    std::array<std::int16_t, block_samples> local{};
    unsigned settling = 5;
    for (;;) {
        std::size_t bytes{};
        const auto status = i2s_channel_read(rx, local.data(), sizeof(local), &bytes, 150);
        if (status != ESP_OK || bytes != sizeof(local)) {
            explicit_bzero(local.data(), sizeof(local));
            portENTER_CRITICAL(&lock);
            mic_status = status == ESP_OK ? ESP_ERR_INVALID_SIZE : status;
            portEXIT_CRITICAL(&lock);
            vTaskSuspend(nullptr);
            continue;
        }
        unsigned nonzero{};
        bool varying{};
        for (const auto sample : local) {
            nonzero += sample != 0;
            varying |= sample != local.front();
        }
        // No sample leaves this worker. The transport has its own tone generator.
        explicit_bzero(local.data(), sizeof(local));
        if (settling) {
            --settling;
            continue;
        }
        portENTER_CRITICAL(&lock);
        counts.samples += block_samples;
        counts.nonzero += nonzero;
        counts.varying += varying;
        portEXIT_CRITICAL(&lock);
    }
}

[[nodiscard]] esp_err_t start_mic(i2s_chan_handle_t& rx) {
    i2s_chan_config_t channel = I2S_CHANNEL_DEFAULT_CONFIG(I2S_NUM_0, I2S_ROLE_MASTER);
    channel.dma_frame_num = block_samples;
    const i2s_pdm_rx_config_t config{
        .clk_cfg = I2S_PDM_RX_CLK_DEFAULT_CONFIG(sample_rate),
        .slot_cfg = I2S_PDM_RX_SLOT_PCM_FMT_DEFAULT_CONFIG(I2S_DATA_BIT_WIDTH_16BIT, I2S_SLOT_MODE_MONO),
        .gpio_cfg = {.clk = GPIO_NUM_42, .din = GPIO_NUM_41, .invert_flags = {}},
    };
    auto status = i2s_new_channel(&channel, nullptr, &rx);
    if (status != ESP_OK) {
        return status;
    }
    status = i2s_channel_init_pdm_rx_mode(rx, &config);
    if (status == ESP_OK) {
        i2s_event_callbacks_t callbacks{};
        callbacks.on_recv_q_ovf = on_overflow;
        status = i2s_channel_register_event_callback(rx, &callbacks, nullptr);
    }
    if (status == ESP_OK) {
        status = i2s_channel_enable(rx);
    }
    if (status != ESP_OK) {
        if (const auto cleanup = i2s_del_channel(rx); cleanup != ESP_OK) {
            std::printf("MEDIA mic_cleanup=%d\n", cleanup);
        }
    }
    return status;
}

}  // namespace

esp_err_t start() {
    static bool attempted{};
    if (std::exchange(attempted, true)) {
        return ESP_ERR_INVALID_STATE;
    }
    if (!esp_psram_is_initialized()) {
        return ESP_ERR_NO_MEM;
    }
    auto* storage = static_cast<std::uint8_t*>(heap_caps_malloc(3 * preview_bytes, MALLOC_CAP_SPIRAM));
    if (!storage) {
        return ESP_ERR_NO_MEM;
    }
    const auto config = sense_camera();
    auto status = esp_camera_init(&config);
    if (status != ESP_OK) {
        heap_caps_free(storage);
        return status;
    }
    writing.data = storage;
    pending.data = storage + preview_bytes;
    held.data = storage + 2 * preview_bytes;
    auto* sensor = esp_camera_sensor_get();
    status = prime_camera(sensor);
    i2s_chan_handle_t rx{};
    if (status == ESP_OK) {
        status = start_mic(rx);
    }
    if (status != ESP_OK) {
        if (const auto cleanup = esp_camera_deinit(); cleanup != ESP_OK) {
            std::printf("MEDIA camera_cleanup=%d\n", cleanup);
        }
        writing = pending = held = {};
        heap_caps_free(storage);
        return status;
    }

    // Boot-lifetime workers and stacks. Publish the first preview before
    // returning so the sender never waits inside the camera driver.
    static StaticTask_t camera_control, mic_control;
    static StackType_t camera_stack[4096], mic_stack[4096];
    camera_task = xTaskCreateStatic(camera_worker, "bars", sizeof(camera_stack), sensor, 5,
                                    camera_stack, &camera_control);
    mic_task = xTaskCreateStatic(mic_worker, "levels", sizeof(mic_stack), rx, 6,
                                 mic_stack, &mic_control);
    begin_period();
    return ESP_OK;
}

std::span<const std::uint8_t> frame() {
    std::span<const std::uint8_t> result{};
    portENTER_CRITICAL(&lock);
    if (!held.size && pending.size) {
        if (esp_timer_get_time() - pending.started_us > fresh_us) {
            ++counts.stale;
            pending.size = 0;
        } else {
            std::swap(held, pending);
            ++counts.taken;
            result = {held.data, held.size};
        }
    }
    portEXIT_CRITICAL(&lock);
    return result;
}

void release() {
    portENTER_CRITICAL(&lock);
    if (held.size) {
        ++counts.released;
        held.size = 0;
    }
    portEXIT_CRITICAL(&lock);
}

void begin_period() {
    portENTER_CRITICAL(&lock);
    counts = {.started_us = esp_timer_get_time(), .pending_in = unsigned(pending.size != 0)};
    portEXIT_CRITICAL(&lock);
}

void report() {
    portENTER_CRITICAL(&lock);
    const auto duration = esp_timer_get_time() - counts.started_us;
    const auto c = counts;
    const auto camera = camera_status;
    const auto mic = mic_status;
    const unsigned queued = pending.size != 0;
    portEXIT_CRITICAL(&lock);
    std::printf("MEDIA capture=%u camera=%d pending_in=%u replaced=%u stale=%u taken=%u released=%u"
                " pending=%u mic=%d samples=%u nonzero=%u varying=%u dma=%u period_us=%" PRId64
                " camera_stack=%u mic_stack=%u\n",
                c.captured, camera, c.pending_in, c.replaced, c.stale, c.taken, c.released,
                queued, mic, c.samples, c.nonzero, c.varying, c.dma_overflows, duration,
                unsigned(uxTaskGetStackHighWaterMark(camera_task)),
                unsigned(uxTaskGetStackHighWaterMark(mic_task)));
}

}  // namespace capture
