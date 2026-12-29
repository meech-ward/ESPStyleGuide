#include "camera.hpp"

#include <esp_camera.h>
#include <esp_heap_caps.h>
#include <esp_timer.h>
#include <freertos/FreeRTOS.h>
#include <freertos/semphr.h>
#include <freertos/task.h>

#include <algorithm>
#include <cstring>
#include <memory>
#include <mutex>

namespace camera {
namespace {

// Static backing avoids allocating a mutex on the first read under pressure.
struct SlotMutex {
    StaticSemaphore_t storage{};
    SemaphoreHandle_t handle = xSemaphoreCreateMutexStatic(&storage);
    void lock() { xSemaphoreTake(handle, portMAX_DELAY); }
    void unlock() { xSemaphoreGive(handle); }
};

SlotMutex mutex;
Stats report;
bool started{};
std::uint8_t* latest{};
std::size_t length{};
std::int64_t started_us{};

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
    config.jpeg_buffer_size = capacity;
    return config;
}

[[nodiscard]] bool looks_like_qvga_jpeg(const camera_fb_t& frame) {
    return frame.format == PIXFORMAT_JPEG && frame.width == 320 && frame.height == 240 &&
           frame.buf && frame.len <= capacity && frame.len >= 4 && frame.buf[0] == 0xff && frame.buf[1] == 0xd8 &&
           frame.buf[frame.len - 2] == 0xff && frame.buf[frame.len - 1] == 0xd9;
}

// esp32-camera 2.2.0 uses bit 8 of reg as the OV2640 bank. Read COM7
// directly because set_colorbar updates the cached state before writing it.
[[nodiscard]] bool bars_active(sensor_t& sensor) {
    const int com7 = sensor.get_reg(&sensor, 0x112, 0xff);
    return com7 > 0 && com7 < 0xff && (com7 & 0x02) != 0;
}

using DriverFrame = std::unique_ptr<camera_fb_t, decltype(&esp_camera_fb_return)>;

[[nodiscard]] esp_err_t prepare(sensor_t* sensor) {
    if (!sensor || sensor->id.PID != OV2640_PID || !sensor->set_colorbar || !sensor->get_reg ||
        sensor->set_colorbar(sensor, 1) != 0 || !bars_active(*sensor)) {
        return ESP_ERR_NOT_SUPPORTED;
    }
    // Drain startup frames before publishing anything. Never fall back to scene capture.
    for (int i = 0; i < 4; ++i) {
        DriverFrame frame{esp_camera_fb_get(), esp_camera_fb_return};
        if (!frame) {
            return ESP_ERR_TIMEOUT;
        }
        if (!bars_active(*sensor)) {
            return ESP_ERR_INVALID_RESPONSE;
        }
    }
    return ESP_OK;
}

// The driver can wait for seconds. No reader waits on that call or the sensor bus.
[[nodiscard]] esp_err_t capture(sensor_t& sensor) {
    DriverFrame frame{esp_camera_fb_get(), esp_camera_fb_return};
    if (!frame) {
        return ESP_ERR_TIMEOUT;
    }
    const auto acquired_us = esp_timer_get_time();
    const bool valid = bars_active(sensor) && looks_like_qvga_jpeg(*frame);
    const std::lock_guard lock{mutex};
    ++report.acquired;
    if (valid) {
        std::memcpy(latest, frame->buf, frame->len);
        length = frame->len;
        started_us = frame->timestamp.tv_sec * 1'000'000LL + frame->timestamp.tv_usec;
        ++report.sequence;
    }
    frame.reset();
    ++report.returned;
    const auto held = esp_timer_get_time() - acquired_us;
    report.hold_us = std::max(report.hold_us, static_cast<std::uint32_t>(held));
    return valid ? ESP_OK : ESP_ERR_INVALID_RESPONSE;
}

esp_err_t fail(esp_err_t status) {
    {
        const std::lock_guard lock{mutex};
        report.status = status;
        ++report.errors;
        length = 0;
    }
    heap_caps_free(latest);
    latest = nullptr;
    return status;
}

esp_err_t stop(esp_err_t status) {
    fail(status);
    if (const auto cleanup = esp_camera_deinit(); cleanup != ESP_OK) {
        const std::lock_guard lock{mutex};
        ++report.errors;
        report.status = cleanup;
        return cleanup;
    }
    return status;
}

void produce(void* context) {
    auto& sensor = *static_cast<sensor_t*>(context);
    while (true) {
        const auto status = capture(sensor);
        const auto remaining = uxTaskGetStackHighWaterMark(nullptr);
        {
            const std::lock_guard lock{mutex};
            report.stack_left = remaining;
        }
        if (status != ESP_OK) {
            stop(status);
            vTaskDelete(nullptr);
            return;
        }
    }
}
}  // namespace

esp_err_t start() {
    if (started) {
        return ESP_ERR_INVALID_STATE;
    }
    started = true;
    latest = static_cast<std::uint8_t*>(heap_caps_malloc(capacity, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT));
    if (!latest) {
        return fail(ESP_ERR_NO_MEM);
    }
    const auto config = camera_config();
    if (const auto status = esp_camera_init(&config); status != ESP_OK) {
        return fail(status);
    }
    auto* sensor = esp_camera_sensor_get();
    if (const auto status = prepare(sensor); status != ESP_OK) {
        return stop(status);
    }
    {
        const std::lock_guard lock{mutex};
        report.status = ESP_OK;
    }
    if (xTaskCreate(produce, "bars", 6144, sensor, 5, nullptr) != pdPASS) {
        return stop(ESP_ERR_NO_MEM);
    }
    return ESP_OK;
}

Stats stats() {
    const std::lock_guard lock{mutex};
    return report;
}

std::optional<Frame> copy(std::span<std::uint8_t> out) {
    const std::lock_guard lock{mutex};
    if (!length || length > out.size()) {
        return std::nullopt;
    }
    const auto age = esp_timer_get_time() - started_us;
    if (age < 0 || age > 500'000) {
        return std::nullopt;
    }
    std::memcpy(out.data(), latest, length);
    return Frame{report.sequence, static_cast<std::uint32_t>(age / 1000), length};
}

}  // namespace camera
