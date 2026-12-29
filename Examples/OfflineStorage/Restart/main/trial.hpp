#pragma once

#include "flash_ring.hpp"

#include <algorithm>
#include <array>
#include <cstdint>
#include <expected>

namespace trial {

// Test firmware only. The ring owns all writes after seeding the initial tear.
constexpr unsigned sectors = 64, slots = 63, sector_size = 4096;
using Word = std::uint32_t;
constexpr Word erased = UINT32_MAX;
constexpr Word set = erased - 1;

enum class Phase { before, intent, reclaim, erased_header, installed, finished };
enum class Fault { layout, occupied, seed, state, open, repair, append, depth, value, release };
using Status = std::expected<void, Fault>;

inline const char* name(Phase phase) {
    switch (phase) {
    case Phase::before: return "before";
    case Phase::intent: return "intent";
    case Phase::reclaim: return "reclaim";
    case Phase::erased_header: return "erased";
    case Phase::installed: return "installed";
    case Phase::finished: return "finished";
    }
    return "invalid";
}

constexpr offline::Sample sample(unsigned serial, unsigned n) {
    return {0x5253540000000000ULL + serial, 5000ULL * n, 7, n,
            19'000 + int(n), 40'000 + n, std::uint16_t(400 + n)};
}

constexpr unsigned address(unsigned serial) {
    return ((serial - 1) % sectors) * sector_size;
}

inline const esp_partition_t* outbox() {
    const auto* p = esp_partition_find_first(ESP_PARTITION_TYPE_DATA,
                                            static_cast<esp_partition_subtype_t>(0x40), "outbox");
    return p && !p->readonly && !p->encrypted && p->address == 0x320000 &&
           p->size == sectors * sector_size && p->erase_size == sector_size ? p : nullptr;
}

template<std::size_t N>
bool blank(const std::array<Word, N>& words) {
    return std::ranges::all_of(words, [](Word word) { return word == erased; });
}

inline Status seed(const esp_partition_t& part) {
    std::array<Word, 64> words{};
    for (unsigned offset = 0; offset < part.size; offset += sizeof(words)) {
        if (esp_partition_read(&part, offset, words.data(), sizeof(words)) != ESP_OK || !blank(words)) {
            return std::unexpected(Fault::occupied);
        }
    }
    // Plant the first two bytes of the identity on erased media. This is
    // a controlled image, independent of the later USB reset timing.
    constexpr Word fragment = 0xffff4e52;
    if (esp_partition_write(&part, 0, &fragment, sizeof(fragment)) != ESP_OK) {
        return std::unexpected(Fault::seed);
    }
    return {};
}

inline std::expected<Phase, Fault> observe(const esp_partition_t& part, unsigned serial) {
    // Read the two header prefixes before open() can finish the handoff.
    std::array<Word, 7> current{}, next{};
    if (esp_partition_read(&part, address(serial), current.data(), sizeof(current)) != ESP_OK ||
        esp_partition_read(&part, address(serial + 1), next.data(), sizeof(next)) != ESP_OK ||
        current[0] != 0x01474e52 || current[1] != serial || current[2] != ~serial) {
        return std::unexpected(Fault::state);
    }
    if (current[4] == erased) {
        return current[3] == erased ? Phase::before : Phase::intent;
    }
    if (next[0] != 0x01474e52 || next[1] != serial + 1 || next[2] != ~(serial + 1)) {
        return blank(next) ? Phase::erased_header : Phase::reclaim;
    }
    return current[5] == set ? Phase::finished : Phase::installed;
}

inline Status release(offline::FlashRing& ring, const offline::Sample& expected) {
    const auto head = ring.oldest();
    if (!head || !*head || **head != expected) {
        return std::unexpected(Fault::value);
    }
    if (!ring.acknowledge(expected.id())) {
        return std::unexpected(Fault::release);
    }
    return {};
}

inline Status fill(offline::FlashRing& ring, unsigned serial, unsigned first, bool retire) {
    for (unsigned n = first; n <= slots; ++n) {
        const auto item = sample(serial, n);
        if (!ring.append(item)) {
            return std::unexpected(Fault::append);
        }
        if (retire) {
            if (auto result = release(ring, item); !result) {
                return result;
            }
        }
    }
    return {};
}

inline Status prime(offline::FlashRing& ring, const esp_partition_t& part, auto pause) {
    if (auto result = seed(part); !result) {
        return result;
    }
    if (!ring.open() || ring.size() || ring.metrics().programmed_bytes != 4 || ring.metrics().erases) {
        return std::unexpected(Fault::repair);
    }
    // Reach the first real wrap. Only sector 64 still has pending samples.
    for (unsigned serial = 1; serial <= sectors; ++serial) {
        if (auto result = fill(ring, serial, 1, serial < sectors); !result) {
            return result;
        }
        pause();
    }
    if (ring.size() != slots || ring.metrics().erases != sectors - 1) {
        return std::unexpected(Fault::depth);
    }
    return {};
}

inline Status verify(offline::FlashRing& ring, unsigned serial, Phase phase) {
    const auto depth = ring.size();
    if (depth != slots && !(phase == Phase::finished && depth == slots + 1)) {
        return std::unexpected(Fault::depth);
    }
    if (ring.metrics().erases || ring.metrics().programmed_bytes != (phase == Phase::installed ? 4u : 0u)) {
        return std::unexpected(Fault::repair);
    }
    for (unsigned n = 1; n <= depth; ++n) {
        if (auto result = release(ring, sample(serial, n)); !result) {
            return result;
        }
    }
    const auto head = ring.oldest();
    if (!head || *head || ring.size()) {
        return std::unexpected(Fault::depth);
    }
    return {};
}

inline std::expected<unsigned, Fault> arm(offline::FlashRing& ring, const esp_partition_t& part,
                                          unsigned serial, Phase phase) {
    const auto erases_before = ring.metrics().erases;
    if (phase == Phase::installed || phase == Phase::finished) {
        ++serial;
        // The racing append can have left the first slot torn, retired or
        // empty. Fill only the remaining space before the next boundary.
        std::array<Word, 16> slot{};
        if (esp_partition_read(&part, address(serial) + sizeof(slot), slot.data(), sizeof(slot)) != ESP_OK) {
            return std::unexpected(Fault::state);
        }
        if (auto result = fill(ring, serial, blank(slot) ? 1 : 2, true); !result) {
            return std::unexpected(result.error());
        }
    }
    if (auto result = fill(ring, ++serial, 1, false); !result) {
        return std::unexpected(result.error());
    }
    if (ring.size() != slots || ring.metrics().erases != erases_before + 1) {
        return std::unexpected(Fault::depth);
    }
    return serial;
}

}  // namespace trial
