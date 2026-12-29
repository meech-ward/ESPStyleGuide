#include "sense_check.hpp"

#include <esp_camera.h>
#include <esp_psram.h>
#include <esp_timer.h>

#include <algorithm>
#include <cinttypes>
#include <cstdio>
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
    config.jpeg_buffer_size = 64 * 1024;
    return config;
}

[[nodiscard]] bool looks_like_qvga_jpeg(const camera_fb_t& frame) {
    return frame.format == PIXFORMAT_JPEG && frame.width == 320 && frame.height == 240 &&
           frame.buf && frame.len >= 4 && frame.buf[0] == 0xff && frame.buf[1] == 0xd8 &&
           frame.buf[frame.len - 2] == 0xff && frame.buf[frame.len - 1] == 0xd9;
}

[[nodiscard]] esp_err_t capture() {
    auto* sensor = esp_camera_sensor_get();
    if (!sensor) {
        return ESP_ERR_INVALID_STATE;
    }
    const auto* info = esp_camera_sensor_get_info(&sensor->id);
    std::printf("CAMERA model=%s pid=0x%04x width=320 height=240 buffers=1\n",
                info ? info->name : "unknown", static_cast<unsigned>(sensor->id.PID));

    constexpr unsigned count = 12;
    unsigned acquired{};
    unsigned returned{};
    unsigned invalid{};
    std::size_t bytes{};
    std::size_t largest{};
    auto status = ESP_OK;
    const auto start = esp_timer_get_time();
    // The stock driver may wait up to four seconds inside one grab.
    for (unsigned index = 0; index < count; ++index) {
        if (esp_timer_get_time() - start >= 6'000'000) {
            status = ESP_ERR_TIMEOUT;
            break;
        }
        auto give_back = [&returned](camera_fb_t* frame) {
            esp_camera_fb_return(frame);
            ++returned;
        };
        const std::unique_ptr<camera_fb_t, decltype(give_back)> frame{esp_camera_fb_get(), give_back};
        if (!frame) {
            status = ESP_ERR_TIMEOUT;
            break;
        }
        ++acquired;
        if (!looks_like_qvga_jpeg(*frame)) {
            ++invalid;
            continue;
        }
        bytes += frame->len;
        largest = std::max(largest, frame->len);
    }
    std::printf("CAMERA acquired=%u returned=%u invalid=%u bytes=%zu largest=%zu elapsed_us=%" PRId64 "\n",
                acquired, returned, invalid, bytes, largest, esp_timer_get_time() - start);
    if (status != ESP_OK) {
        return status;
    }
    return invalid == 0 && returned == count ? ESP_OK : ESP_ERR_INVALID_RESPONSE;
}

}  // namespace

esp_err_t check_camera() {
    if (!esp_psram_is_initialized()) {
        return ESP_ERR_NO_MEM;
    }
    const auto config = camera_config();
    const auto init = esp_camera_init(&config);
    if (init != ESP_OK) {
        std::printf("CAMERA init=%s code=%d\n", esp_err_to_name(init), init);
        return init;
    }
    const auto result = capture();
    const auto stopped = esp_camera_deinit();
    if (stopped != ESP_OK) {
        std::printf("CAMERA deinit=%s\n", esp_err_to_name(stopped));
    }
    return result == ESP_OK ? stopped : result;
}
