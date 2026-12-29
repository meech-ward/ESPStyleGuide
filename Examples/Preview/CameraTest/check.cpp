#include "camera.hpp"

#include <esp_camera.h>
#include <esp_heap_caps.h>
#include <esp_timer.h>
#include <freertos/semphr.h>
#include <freertos/task.h>

#include <array>
#include <cassert>
#include <cstdlib>
#include <string_view>

namespace {
std::string_view trial;
std::int64_t now = 1'000'000;
void* allocation{};
bool initialized{}, closed{}, borrowed{}, enabled{}, deleted{};
unsigned requests{}, returns{}, checks{};
void (*worker)(void*);
void* context{};

using Bytes = std::array<std::uint8_t, 5>;
Bytes buffer{};
camera_fb_t frame{};
std::int64_t timestamp{};

Bytes jpeg(unsigned index) {
    return {0xff, 0xd8, static_cast<std::uint8_t>(index), 0xff, 0xd9};
}

int enable(sensor_t*, int on) {
    assert(on == 1);
    enabled = true;
    return trial == "enable" ? -1 : 0;
}

int read_register(sensor_t*, int reg, int mask) {
    assert(!locked && enabled && reg == 0x112 && mask == 0xff);
    ++checks;
    now += requests == 5 ? 240 : 30;
    if (trial == "readback") return 0xff;  // Stuck high includes the color-bar bit.
    if (trial == "warm-bars" && requests == 2) return 0;
    if (trial == "bars" && requests == 7) return 0;
    return 0x02;
}

// Run a reader while the producer asks for its next frame. The driver has
// already reclaimed and overwritten the bytes of the preceding frame.
void inspect_previous(unsigned index) {
    const auto report = camera::stats();
    assert(report.sequence == index - 4 && report.status == ESP_OK);
    assert(report.acquired == report.sequence && report.returned == report.acquired);
    assert(report.hold_us == 240 && report.stack_left == 1234);

    Bytes out{};
    assert(!camera::copy(std::span{out}.first(4)));
    assert(out == Bytes{});
    if (index == 6) {
        // Leave the second frame fresh. Cleanup itself must revoke the copy.
        const auto second = camera::copy(out);
        assert(second && second->sequence == 2 && second->age_ms == 10 && out == jpeg(index));
        return;
    }
    now = timestamp + 500'000;
    const auto fresh = camera::copy(out);
    assert(fresh && fresh->sequence == report.sequence && fresh->age_ms == 500);
    assert(fresh->bytes == out.size() && out == jpeg(index));
    ++now;
    out.fill(0);
    assert(!camera::copy(out) && out == Bytes{});
}
}  // namespace

std::int64_t esp_timer_get_time() { return now; }

void* heap_caps_malloc(std::size_t bytes, unsigned caps) {
    assert(!allocation && requests == 0 && bytes == camera::capacity);
    assert(caps == (MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT));
    if (trial == "memory") return nullptr;
    allocation = std::malloc(bytes);
    assert(allocation);
    return allocation;
}

void heap_caps_free(void* ptr) {
    assert(ptr == allocation);
    std::free(ptr);
    allocation = nullptr;
}

esp_err_t esp_camera_init(const camera_config_t* config) {
    assert(allocation && !initialized);
    assert(config->pixel_format == PIXFORMAT_JPEG && config->frame_size == FRAMESIZE_QVGA);
    assert(config->fb_location == CAMERA_FB_IN_PSRAM && config->fb_count == 1);
    assert(config->jpeg_buffer_size == camera::capacity);
    if (trial == "init") return ESP_FAIL;
    initialized = true;
    return ESP_OK;
}

sensor_t* esp_camera_sensor_get() {
    assert(initialized);
    static sensor_t sensor{{trial == "sensor" ? 0 : OV2640_PID}, enable, read_register};
    return &sensor;
}

camera_fb_t* esp_camera_fb_get() {
    assert(enabled && initialized && !borrowed && !closed && !locked);
    if (requests >= 5) inspect_previous(requests);
    ++requests;
    assert(requests <= 7);  // A failed check must stop the worker.
    if (trial == "warm-timeout" && requests == 2) return nullptr;
    if ((trial == "timeout" || trial == "cleanup") && requests == 7) return nullptr;
    borrowed = true;
    buffer = jpeg(requests);
    if (trial == "jpeg" && requests == 7) buffer.back() = 0;
    timestamp = now;
    frame = {buffer.data(), buffer.size(), 320, 240, PIXFORMAT_JPEG, {}};
    frame.timestamp.tv_sec = now / 1'000'000;
    frame.timestamp.tv_usec = now % 1'000'000;
    now += 10'000;
    return &frame;
}

void esp_camera_fb_return(camera_fb_t* loan) {
    assert(borrowed && loan == &frame);
    borrowed = false;
    ++returns;
    buffer.fill(0);
}

esp_err_t esp_camera_deinit() {
    assert(initialized && !closed && !borrowed);
    closed = true;
    return trial == "cleanup" ? ESP_FAIL : ESP_OK;
}

int xTaskCreate(void (*entry)(void*), const char*, unsigned, void* arg, unsigned, void*) {
    assert(returns == 4 && checks == 5 && !borrowed);
    if (trial == "task") return 0;
    context = arg;
    worker = entry;
    return pdPASS;
}

unsigned uxTaskGetStackHighWaterMark(void*) { return 1234; }

void vTaskDelete(void*) {
    assert(closed && !allocation && !deleted);
    deleted = true;
}

int main(int argc, char** argv) {
    assert(argc == 2);
    trial = argv[1];
    Bytes out{};
    assert(!camera::copy(out));
    const auto started = camera::start();
    assert(!camera::copy(out));  // Discarded warmup frames never become previews.
    assert(camera::start() == ESP_ERR_INVALID_STATE);
    const bool runs = trial == "bars" || trial == "jpeg" || trial == "timeout" || trial == "cleanup";
    assert((worker != nullptr) == runs);
    if (runs) {
        assert(started == ESP_OK);
        worker(context);
        assert(deleted);
    }
    const auto stats = camera::stats();
    assert(!allocation && !borrowed && !locked && !camera::copy(out));
    assert(initialized == closed && stats.errors == (trial == "cleanup" ? 2u : 1u));
    assert(stats.acquired == stats.returned);
    if (!worker) {
        assert(started == stats.status && stats.sequence == 0 && stats.acquired == 0);
        if (trial == "memory") {
            assert(started == ESP_ERR_NO_MEM && !initialized);
        } else if (trial == "task") {
            assert(started == ESP_ERR_NO_MEM && returns == 4);
        } else if (trial == "init") {
            assert(started == ESP_FAIL && !initialized);
        } else if (trial == "warm-timeout") {
            assert(started == ESP_ERR_TIMEOUT && returns == 1);
        } else if (trial == "warm-bars") {
            assert(started == ESP_ERR_INVALID_RESPONSE && returns == 2);
        } else {
            assert(started == ESP_ERR_NOT_SUPPORTED && !requests);
            assert(enabled == (trial != "sensor"));
            assert(checks == (trial == "readback" ? 1u : 0u));
        }
        return 0;
    }

    assert(stats.sequence == 2 && returns == 4 + stats.acquired);
    assert(checks == returns + 1);
    if (trial == "bars" || trial == "jpeg") {
        assert(stats.status == ESP_ERR_INVALID_RESPONSE && stats.acquired == 3);
    } else {
        assert(stats.status == (trial == "cleanup" ? ESP_FAIL : ESP_ERR_TIMEOUT));
        assert(stats.acquired == 2);
    }
}
