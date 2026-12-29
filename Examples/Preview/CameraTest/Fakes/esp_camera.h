#pragma once

#include <esp_err.h>
#include <cstddef>
#include <cstdint>
#include <sys/time.h>

// The host checks only fields the producer supplies or consumes.
enum {
    LEDC_TIMER_0, LEDC_CHANNEL_0, PIXFORMAT_JPEG, FRAMESIZE_QVGA,
    CAMERA_FB_IN_PSRAM, CAMERA_GRAB_WHEN_EMPTY, OV2640_PID
};

struct camera_config_t {
    int pin_pwdn, pin_reset, pin_xclk, pin_sccb_sda, pin_sccb_scl;
    int pin_d0, pin_d1, pin_d2, pin_d3, pin_d4, pin_d5, pin_d6, pin_d7;
    int pin_vsync, pin_href, pin_pclk, xclk_freq_hz;
    int ledc_timer, ledc_channel, pixel_format, frame_size, jpeg_quality;
    int fb_count, fb_location, grab_mode;
    std::size_t jpeg_buffer_size;
};

struct sensor_t {
    struct { int PID; } id;
    int (*set_colorbar)(sensor_t*, int);
    int (*get_reg)(sensor_t*, int, int);
};

struct camera_fb_t {
    std::uint8_t* buf;
    std::size_t len;
    int width, height, format;
    timeval timestamp;
};

esp_err_t esp_camera_init(const camera_config_t*);
esp_err_t esp_camera_deinit();
sensor_t* esp_camera_sensor_get();
camera_fb_t* esp_camera_fb_get();
void esp_camera_fb_return(camera_fb_t*);
