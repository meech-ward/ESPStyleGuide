#include "capture.hpp"

#include <esp_camera.h>
#include <esp_timer.h>
#include <freertos/task.h>

#include <algorithm>
#include <cstring>
#include <memory>

namespace {

// XIAO ESP32-S3 Sense expansion connector. D0 through D7 are camera data lines.
[[nodiscard]] camera_config_t camera_config() {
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
    config.jpeg_buffer_size = frame_bytes;
    return config;
}

[[nodiscard]] bool looks_like_qvga_jpeg(const camera_fb_t& frame) {
    return frame.format == PIXFORMAT_JPEG && frame.width == 320 && frame.height == 240 &&
           frame.buf && frame.len <= frame_bytes && frame.len >= 4 && frame.buf[0] == 0xff && frame.buf[1] == 0xd8 &&
           frame.buf[frame.len - 2] == 0xff && frame.buf[frame.len - 1] == 0xd9;
}

// esp32-camera 2.2.0 uses bit 8 of reg as the OV2640 bank. Read COM7
// directly because set_colorbar updates the cached state before writing it.
[[nodiscard]] bool bars_active(sensor_t& sensor) {
    const int com7 = sensor.get_reg(&sensor, 0x112, 0xff);
    return com7 > 0 && com7 < 0xff && (com7 & 0x02) != 0;
}

[[nodiscard]] esp_err_t capture(Streams& streams) {
    auto* sensor = esp_camera_sensor_get();
    if (!sensor || sensor->id.PID != OV2640_PID || !sensor->set_colorbar || !sensor->get_reg ||
        sensor->set_colorbar(sensor, 1) != 0 || !bars_active(*sensor)) {
        return ESP_ERR_NOT_SUPPORTED;
    }

    auto& report = streams.video;
    // Discard any frame queued during startup and let the test pattern settle.
    for (int i = 0; i < 4 && !streams.cancel; ++i) {
        auto* frame = esp_camera_fb_get();
        if (!frame) {
            return ESP_ERR_TIMEOUT;
        }
        esp_camera_fb_return(frame);
        ++report.warmup;
#if CONFIG_SENSE_STREAM_LOOPBACK
        probe = Probe::warming;
#endif
    }
    const auto start = esp_timer_get_time();
    for (unsigned index = 0; index < frame_count * streams.batches && !streams.cancel; ++index) {
        if (esp_timer_get_time() - start > 6'000'000) {
            return ESP_ERR_TIMEOUT;
        }
        auto* frame = esp_camera_fb_get();
        if (!frame) {
            return ESP_ERR_TIMEOUT;
        }
        const auto acquired = esp_timer_get_time();
        ++report.acquired;
        auto release = [&](camera_fb_t* borrowed) {
            esp_camera_fb_return(borrowed);
            ++report.returned;
            report.max_hold_us = std::max(report.max_hold_us, esp_timer_get_time() - acquired);
        };
        const std::unique_ptr<camera_fb_t, decltype(release)> held{frame, release};
        if (!bars_active(*sensor) || !looks_like_qvga_jpeg(*held)) {
            return ESP_ERR_INVALID_RESPONSE;
        }

        // One slot may be sending and one pending. A third is always writable.
        Preview next{.sequence = index,
                     .started_us = held->timestamp.tv_sec * 1'000'000LL + held->timestamp.tv_usec,
                     .slot = nullptr, .size = held->len};
        if (xQueueReceive(streams.free_slots, &next.slot, 0) != pdTRUE) {
            return ESP_ERR_INVALID_STATE;
        }
        std::memcpy(next.slot, held->buf, next.size);
        Preview stale{};
        if (xQueueReceive(streams.preview, &stale, 0) == pdTRUE) {
            ++report.replaced;
            if (xQueueSend(streams.free_slots, &stale.slot, 0) != pdTRUE) {
                return ESP_ERR_INVALID_STATE;
            }
        }
        if (xQueueSend(streams.preview, &next, 0) != pdTRUE) {
            return ESP_ERR_INVALID_STATE;
        }
    }
    report.elapsed_us = esp_timer_get_time() - start;
    return ESP_OK;
}
}  // namespace

void camera_task(void* argument) {
    auto& streams = *static_cast<Streams*>(argument);
    while (true) {
        ulTaskNotifyTake(pdTRUE, portMAX_DELAY);
        const auto config = camera_config();
        auto status = esp_camera_init(&config);
        if (status == ESP_OK) {
            status = capture(streams);
            const auto stopped = esp_camera_deinit();
            if (status == ESP_OK) {
                status = stopped;
            }
        }
        streams.video.status = status;
        streams.video.stack_left = uxTaskGetStackHighWaterMark(nullptr);
        streams.video_done = true;
    }
}
