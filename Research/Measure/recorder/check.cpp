#include <recording/recorder.hpp>
#include <cstddef>
#include <cstdint>
#include <variant>

using recording::Reading;
using recording::Status;
constexpr std::size_t capacity = 128;
using Lab = recording::Recorder<capacity>;
struct Plain {
    std::uint16_t slots[capacity]{};
    std::size_t head = 0;
    std::size_t size = 0;
    Status empty = Status::waiting;
};

// Both callers expose 0..65535 for samples and three disjoint codes for statuses.
constexpr unsigned code(Status state) { return 65536u + static_cast<unsigned>(state); }
extern "C" {
void lab_offer(Lab& ring, std::uint16_t value) { ring.offer({value}); }
void lab_finish(Lab& ring) { ring.finish(); }
unsigned lab_poll(Lab& ring) {
    const auto item = ring.poll();
    if (const auto* reading = std::get_if<Reading>(&item)) {
        return reading->millivolts;
    }
    return code(std::get<Status>(item));
}

void plain_offer(Plain& ring, std::uint16_t value) {
    if (ring.empty != Status::waiting) {
        return;
    }
    if (ring.size == capacity) {
        ring.empty = Status::overflow;
        return;
    }
    ring.slots[(ring.head + ring.size) % capacity] = value;
    ++ring.size;
}
void plain_finish(Plain& ring) {
    if (ring.empty == Status::waiting) {
        ring.empty = Status::finished;
    }
}
unsigned plain_poll(Plain& ring) {
    if (ring.size == 0) {
        return code(ring.empty);
    }
    const auto value = ring.slots[ring.head];
    ring.head = (ring.head + 1) % capacity;
    --ring.size;
    return value;
}

#ifndef HOST_CHECK
// Measure object layout separately from the code. Match round 4's queue payload.
struct Message {
    unsigned sequence;
    Reading reading;
    bool finish;
};
unsigned char lab_bytes[sizeof(Lab)];
unsigned char plain_bytes[sizeof(Plain)];
unsigned char samples_bytes[4 * sizeof(Reading)];
unsigned char stamped_bytes[4 * sizeof(Message)];
#endif
}

#ifdef HOST_CHECK
#include <cstdio>
#include <cstdlib>

void run(bool overflow) {
    Lab lab;
    Plain plain;
    const auto offer = [&](std::uint16_t value) {
        lab_offer(lab, value);
        plain_offer(plain, value);
    };
    const auto expect = [&](unsigned expected) {
        if (lab_poll(lab) != expected || plain_poll(plain) != expected) {
            std::abort();
        }
    };
    expect(code(Status::waiting));
    offer(65535);
    expect(65535);
    for (unsigned i = 0; i < capacity; ++i) {
        offer(i / 2);
    }
    if (overflow) {
        offer(999);
    }
    lab_finish(lab);
    plain_finish(plain);
    for (unsigned i = 0; i < capacity; ++i) {
        expect(i / 2);
    }
    offer(42);
    const auto terminal = code(overflow ? Status::overflow : Status::finished);
    expect(terminal);
    expect(terminal);
}

int main() {
    run(false);
    run(true);
    std::puts("Both 128-slot rings passed wraparound, finish and overflow.");
}
#endif
