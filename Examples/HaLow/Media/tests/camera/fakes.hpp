#pragma once

// Host substitutes for the SDK calls used by capture.cpp. The fixture drives
// the two workers explicitly. Driver timing and JPEG decoding need other tests.
#include <array>
#include <cassert>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <mutex>

constexpr int ESP_OK = 0, ESP_ERR_NO_MEM = 1, ESP_ERR_INVALID_STATE = 2, ESP_ERR_TIMEOUT = 3;
constexpr int ESP_ERR_INVALID_RESPONSE = 4, ESP_ERR_NOT_SUPPORTED = 5, ESP_ERR_INVALID_SIZE = 6;
using portMUX_TYPE = std::mutex;
#define portMUX_INITIALIZER_UNLOCKED {}
#define portENTER_CRITICAL(mux) (mux)->lock()
#define portEXIT_CRITICAL(mux) (mux)->unlock()
#define portENTER_CRITICAL_ISR portENTER_CRITICAL
#define portEXIT_CRITICAL_ISR portEXIT_CRITICAL
#define IRAM_ATTR
// A terminal suspension ends the simulated worker. No task is ever resumed.
#define vTaskSuspend(task) return
using TaskHandle_t = void*;
using StackType_t = std::uint8_t;
using StaticTask_t = int;
TaskHandle_t xTaskCreateStatic(void (*)(void*), const char*, unsigned, void*, unsigned,
                               StackType_t*, StaticTask_t* task) { return task; }
unsigned uxTaskGetStackHighWaterMark(TaskHandle_t) { return 0; }

constexpr int MALLOC_CAP_SPIRAM = 1;
bool esp_psram_is_initialized() { return true; }
void* heap_caps_malloc(std::size_t n, int) { return std::malloc(n); }
void heap_caps_free(void* p) { std::free(p); }
std::int64_t now_us{};
std::int64_t esp_timer_get_time() { return now_us; }

constexpr int LEDC_TIMER_0 = 0, LEDC_CHANNEL_0 = 0, PIXFORMAT_JPEG = 1, FRAMESIZE_QVGA = 2;
constexpr int CAMERA_FB_IN_PSRAM = 1, CAMERA_GRAB_WHEN_EMPTY = 0, OV2640_PID = 0x26;
struct camera_config_t {
    int pin_pwdn, pin_reset, pin_xclk, pin_sccb_sda, pin_sccb_scl;
    int pin_d0, pin_d1, pin_d2, pin_d3, pin_d4, pin_d5, pin_d6, pin_d7, pin_vsync, pin_href, pin_pclk;
    int xclk_freq_hz, ledc_timer, ledc_channel, pixel_format, frame_size, jpeg_quality;
    int fb_count, fb_location, grab_mode, jpeg_buffer_size;
};
int com7 = 2, write_result{};
struct sensor_t {
    struct { int PID = OV2640_PID; } id;
    int (*set_colorbar)(sensor_t*, int) = [](sensor_t*, int value) {
        assert(value == 1);
        return write_result;
    };
    int (*get_reg)(sensor_t*, int, int) = [](sensor_t*, int reg, int mask) {
        assert(reg == 0x112 && mask == 0xff);
        return com7;
    };
};
sensor_t sensor;
sensor_t* esp_camera_sensor_get() { return &sensor; }
int esp_camera_init(const camera_config_t*) { return ESP_OK; }
int esp_camera_deinit() { return ESP_OK; }

std::uint8_t pixels[]{0xff, 0xd8, 0, 0xff, 0xd9};
struct camera_fb_t {
    int format = PIXFORMAT_JPEG, width = 320, height = 240;
    std::uint8_t* buf = pixels;
    std::size_t len = sizeof(pixels);
    struct { std::int64_t tv_sec{}, tv_usec{}; } timestamp;
};
camera_fb_t picture;
unsigned acquired{}, returned{}, bad_read_at{};
camera_fb_t* esp_camera_fb_get() {
    // A bad COM7 read must stop the worker on its very first attempt.
    assert(acquired == returned && (com7 != 0xff || acquired == bad_read_at));
    pixels[2] = static_cast<std::uint8_t>(++acquired);
    picture.timestamp = {now_us / 1'000'000, now_us % 1'000'000};
    return &picture;
}
void esp_camera_fb_return(camera_fb_t* fb) {
    ++returned;
    assert(fb == &picture && acquired == returned);
    pixels[2] = 0;  // Driver storage cannot back a borrowed preview.
}

using i2s_chan_handle_t = void*;
struct i2s_event_data_t {};
struct i2s_chan_config_t { unsigned dma_frame_num; };
struct i2s_pdm_rx_config_t {
    unsigned clk_cfg, slot_cfg;
    struct { int clk, din, invert_flags; } gpio_cfg;
};
struct i2s_event_callbacks_t {
    bool (*on_recv_q_ovf)(i2s_chan_handle_t, i2s_event_data_t*, void*);
};
constexpr int GPIO_NUM_42 = 42, GPIO_NUM_41 = 41;
#define I2S_CHANNEL_DEFAULT_CONFIG(...) {}
#define I2S_PDM_RX_CLK_DEFAULT_CONFIG(rate) rate
#define I2S_PDM_RX_SLOT_PCM_FMT_DEFAULT_CONFIG(...) 0
#ifdef __APPLE__
#define explicit_bzero(p, n) std::memset(p, 0, n)
#endif
int mic_result{};
unsigned blocks{};
i2s_event_callbacks_t callbacks;
int i2s_new_channel(i2s_chan_config_t*, void*, i2s_chan_handle_t* rx) {
    *rx = &blocks;
    return ESP_OK;
}
int i2s_channel_init_pdm_rx_mode(void*, const i2s_pdm_rx_config_t*) { return ESP_OK; }
int i2s_channel_register_event_callback(void*, i2s_event_callbacks_t* cb, void*) {
    callbacks = *cb;
    return ESP_OK;
}
int i2s_channel_enable(void*) { return mic_result; }
int i2s_del_channel(void*) { return ESP_OK; }
int i2s_channel_read(void*, std::int16_t* p, std::size_t size, std::size_t* bytes, unsigned) {
    assert(size == 640 && blocks < 9);
    for (unsigned i = 0; i < 320; ++i) {
        assert(p[i] == 0);  // The previous block was erased before the next read.
        p[i] = i & 1;
    }
    *bytes = size;
    return ++blocks <= 8 ? ESP_OK : ESP_ERR_TIMEOUT;
}
