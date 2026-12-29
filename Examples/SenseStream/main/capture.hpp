#pragma once

#include <esp_err.h>
#include <freertos/FreeRTOS.h>
#include <freertos/queue.h>

#include <array>
#include <atomic>
#include <cstddef>
#include <cstdint>
#include <type_traits>

constexpr unsigned frame_count = 40;
constexpr unsigned frame_bytes = 64 * 1024;
constexpr unsigned slot_count = 3;
constexpr unsigned sample_rate = 16'000;
constexpr unsigned block_count = 100;
constexpr unsigned block_samples = sample_rate / 50;
constexpr unsigned fifo_blocks = 4;

struct Preview {
    unsigned sequence;
    std::int64_t started_us;
    std::uint8_t* slot;
    std::size_t size;
};

struct Tone {
    unsigned sequence;
    std::int64_t captured_us;
    std::array<std::int16_t, block_samples> pcm;
};

static_assert(std::is_trivially_copyable_v<Preview> && std::is_trivially_copyable_v<Tone>);

struct CameraReport {
    esp_err_t status{};
    unsigned warmup{};
    unsigned acquired{};
    unsigned returned{};
    unsigned replaced{};
    unsigned stack_left{};
    std::int64_t max_hold_us{};
    std::int64_t elapsed_us{};
};

struct AudioReport {
    esp_err_t status{};
    unsigned captured{};
    unsigned dropped{};
    unsigned dma_overflows{};
    unsigned stack_left{};
    std::int64_t elapsed_us{};
};

// Only the owning producer writes its report. The socket task reads it after
// the matching done flag. No actor holds a sensor buffer across a socket call.
struct Streams {
    QueueHandle_t free_slots{};
    QueueHandle_t preview{};
    QueueHandle_t tones{};
    unsigned batches{1};
    std::atomic_bool cancel{};
    std::atomic_bool video_done{true};
    std::atomic_bool audio_done{true};
    CameraReport video{};
    AudioReport audio{};
};

#if CONFIG_SENSE_STREAM_LOOPBACK
// The local test client never reads a producer report while capture is active.
enum class Probe : std::uint8_t { starting, warming, joined, failed };
inline std::atomic<Probe> probe{};
#endif

void camera_task(void* argument);
void microphone_task(void* argument);
