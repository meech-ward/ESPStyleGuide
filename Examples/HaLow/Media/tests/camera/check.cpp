// Use the actual publication step and counters without adding test hooks to
// the firmware. Each fake camera grab changes a single byte in the same buffer.
#include "../../capture.cpp"

#include <atomic>
#include <string_view>
#include <thread>

namespace {

void failed_boot(std::string_view scenario) {
    int expected = ESP_ERR_NOT_SUPPORTED;
    if (scenario == "wrong-sensor") {
        sensor.id.PID = 0x42;
    } else if (scenario == "write-failure") {
        write_result = -1;
    } else if (scenario == "no-bars") {
        com7 = 0;
    } else {
        assert(scenario == "mic-failure");
        mic_result = expected = ESP_ERR_TIMEOUT;
    }
    assert(capture::start() == expected);
    assert(capture::frame().empty() && acquired == returned);
    assert(capture::start() == ESP_ERR_INVALID_STATE);
}

void previews() {
    using namespace capture;
    assert(start() == ESP_OK && acquired == 5 && acquired == returned);
    const auto first = frame();
    assert(first.size() == sizeof(pixels) && first[2] == 5);
    for (int i = 0; i < 10; ++i) {
        assert(publish(sensor) == ESP_OK);
        assert(first[2] == 5 && frame().empty());
    }
    release();
    assert(counts.replaced == 9 && counts.pending_in == 1);
    now_us += 250'000;
    const auto latest = frame();
    assert(!latest.empty() && latest[2] == 15);
    release();
    assert(frame().empty());
    assert(publish(sensor) == ESP_OK);
    now_us += 250'001;
    assert(frame().empty() && counts.stale == 1);

    picture.len = 16 * 1024 + 1;
    assert(publish(sensor) == ESP_ERR_INVALID_RESPONSE);
    picture.len = sizeof(pixels);
    picture.width = 321;
    assert(publish(sensor) == ESP_ERR_INVALID_RESPONSE);
    picture.width = 320;
    pixels[4] = 0;
    assert(publish(sensor) == ESP_ERR_INVALID_RESPONSE);
    pixels[4] = 0xd9;
    com7 = 0;
    assert(publish(sensor) == ESP_ERR_INVALID_RESPONSE && frame().empty());
    com7 = 2;
}

void concurrent_handoff() {
    using namespace capture;
    begin_period();
    std::atomic<bool> done{};
    std::thread camera([&] {
        for (unsigned i = 0; i < 10'000; ++i) {
            assert(publish(sensor) == ESP_OK);
            std::this_thread::yield();
        }
        done = true;
    });
    while (!done) {
        if (const auto view = frame(); !view.empty()) {
            const auto id = view[2];
            std::this_thread::yield();
            assert(view[2] == id);
            release();
        }
    }
    camera.join();
    assert(counts.captured == 10'000 && counts.taken == counts.released);
    assert(counts.captured == counts.replaced + counts.taken + (pending.size != 0));
    assert(publish(sensor) == ESP_OK);
    bad_read_at = acquired;
    com7 = 0xff;  // An all-ones read has the color bar bit set too.
    camera_worker(&sensor);
    assert(camera_status == ESP_ERR_INVALID_RESPONSE && acquired == returned);
    assert(frame().empty() && counts.stale == 1);
}

void microphone() {
    using namespace capture;
    begin_period();
    mic_worker(&blocks);
    assert(mic_status == ESP_ERR_TIMEOUT);
    assert(counts.samples == 3 * 320 && counts.nonzero == 3 * 160 && counts.varying == 3);
    assert(callbacks.on_recv_q_ovf && !callbacks.on_recv_q_ovf(nullptr, nullptr, nullptr));
    assert(counts.dma_overflows == 1);
    begin_period();
    assert(counts.samples == 0 && counts.dma_overflows == 0 && mic_status == ESP_ERR_TIMEOUT);
}

}  // namespace

int main(int argc, char** argv) {
    assert(argc == 2);
    const std::string_view scenario = argv[1];
    if (scenario == "streaming") {
        previews();
        concurrent_handoff();
        microphone();
    } else {
        failed_boot(scenario);
    }
}
