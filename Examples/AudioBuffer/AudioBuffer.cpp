#include <array>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <initializer_list>

namespace {

constexpr std::size_t block_ms = 20;
constexpr std::size_t samples_per_block = 16'000 * block_ms / 1'000;
constexpr std::size_t capacity = 4;
constexpr std::size_t session_blocks = 10;

struct Block {
    std::size_t sequence;
    std::array<std::int16_t, samples_per_block> samples;
};

Block synthetic_block(std::size_t sequence) {
    Block block{sequence, {}};
    for (std::size_t i = 0; i < block.samples.size(); ++i) {
        const auto index = sequence * samples_per_block + i;
        block.samples[i] = static_cast<std::int16_t>(static_cast<int>(index) - 1'600);
    }
    return block;
}

// One owner advances both schedules. The producer never waits for space.
bool run(std::size_t paused_blocks, std::initializer_list<std::size_t> expected) {
    std::array<Block, capacity> queue;
    std::size_t head = 0;
    std::size_t pending = 0;
    std::size_t dropped = 0;
    std::size_t produced = 0;

    auto capture = [&] {
        const auto block = synthetic_block(produced++);
        if (pending == capacity) {
            ++dropped;
            return;
        }
        queue[(head + pending) % capacity] = block;
        ++pending;
    };

    std::size_t delivered = 0;
    std::size_t next = 0;
    std::size_t gaps = 0;
    auto send_one = [&] {
        const auto& block = queue[head];
        if (delivered == expected.size() || block.sequence != expected.begin()[delivered] ||
            block.samples != synthetic_block(block.sequence).samples) {
            return false;
        }
        gaps += block.sequence - next;
        next = block.sequence + 1;
        ++delivered;
        head = (head + 1) % capacity;
        --pending;
        return true;
    };

    // After the pause the sender has time for two blocks before each arrival.
    for (std::size_t tick = 0; tick < session_blocks; ++tick) {
        if (tick >= paused_blocks) {
            for (int i = 0; i < 2 && pending != 0; ++i) {
                if (!send_one()) {
                    return false;
                }
            }
        }
        capture();
    }

    // Publish the exclusive end separately, even when all four slots are full.
    const auto end = produced;
    while (pending != 0) {
        if (!send_one()) {
            return false;
        }
    }
    const auto trailing = end - next;
    if (end != session_blocks || delivered != expected.size() ||
        delivered + dropped != end || gaps + trailing != dropped) {
        return false;
    }
    std::printf("Pause %3zu ms  delivered %4zu samples  lost %4zu  trailing %4zu\n",
                paused_blocks * block_ms, delivered * samples_per_block,
                dropped * samples_per_block, trailing * samples_per_block);
    return true;
}

}  // namespace

int main() {
    const std::initializer_list<std::size_t> all{0, 1, 2, 3, 4, 5, 6, 7, 8, 9};
    if (!run(0, all) || !run(4, all) || !run(7, {0, 1, 2, 3, 7, 8, 9}) ||
        !run(10, {0, 1, 2, 3})) {
        std::fputs("Audio order, sample data or loss accounting failed.\n", stderr);
        return 1;
    }
    std::printf("Four slots use %zu bytes including sequence numbers.\n",
                sizeof(std::array<Block, capacity>));
}
