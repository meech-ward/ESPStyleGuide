#include "flash_ring.hpp"

#include <algorithm>
#include <array>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <optional>
#include <queue>
#include <source_location>
#include <string_view>

namespace {

using namespace offline;
using Byte = unsigned char;
constexpr std::size_t sector = 4096;
constexpr unsigned slots = 63;
esp_partition_t part{0x320000, 64 * sector, sector, false, false};
std::array<Byte, 64 * sector> bytes;
std::array<unsigned, 64> erases;
std::size_t programmed_bytes{};
enum class Erase { partial, zeros, noise };
struct Cut {
    unsigned operation{}; // Count down modifying calls. Zero disables failures.
    unsigned bits{};
    unsigned erase_stride{};
    Erase erase{};
    unsigned seed{};
};
Cut cut{};
unsigned trials{};
bool read_error{};

void check(bool value, std::source_location site = std::source_location::current()) {
    if (!value) {
        std::fprintf(stderr, "FlashRing check failed at line %u, trial %u, cut %u/%u\n",
                     site.line(), trials, cut.operation, cut.bits);
        std::exit(EXIT_FAILURE);
    }
}

Sample sample(unsigned n) {
    return {0xaabbccdd11223344, 5'000ULL * n, 7, n, -1234, 45678, std::uint16_t(400 + n % 700)};
}

void head(FlashRing& ring, unsigned n) {
    const auto item = ring.oldest();
    check(item && *item && **item == sample(n));
}

void take(FlashRing& ring, unsigned n) {
    head(ring, n);
    check(ring.acknowledge(sample(n).id()).has_value());
}

void empty(FlashRing& ring) {
    const auto item = ring.oldest();
    check(!ring.size() && item && !*item);
}

void fill(FlashRing& ring, unsigned first, unsigned last) {
    for (auto n = first; n <= last; ++n) {
        check(ring.append(sample(n)).has_value());
    }
}

void steady_full_wrap() {
    bytes.fill(0xff);
    constexpr unsigned capacity = 63 * slots;
    {
        FlashRing ring;
        check(ring.append(sample(1)) == std::unexpected(Error::unavailable));
        check(ring.open().has_value() && ring.capacity() == capacity);
        empty(ring);
        check(ring.acknowledge(sample(1).id()) == std::unexpected(Error::stale));
        check(ring.append(sample(0)) == std::unexpected(Error::invalid));
        for (unsigned n = 1; n <= 512; ++n) {
            fill(ring, n, n);
            if (n > 96) {
                take(ring, n - 96);
            }
        }
        for (unsigned n = 417; n <= 512; ++n) {
            take(ring, n);
        }
        empty(ring);
        check(ring.metrics().programmed_bytes == 12 + 512 * 60 + 8 * 24);
        check(ring.metrics().erases == 8);
        fill(ring, 513, 512 + capacity);
        check(ring.append(sample(513 + capacity)) == std::unexpected(Error::full));
        check(ring.acknowledge(sample(514).id()) == std::unexpected(Error::stale));
        auto foreign = sample(513).id();
        ++foreign.boot;
        check(ring.acknowledge(foreign) == std::unexpected(Error::stale));
        take(ring, 513);
        fill(ring, 513 + capacity, 513 + capacity);
    }
    constexpr unsigned wraps = 3 * 64 * slots;
    {
        FlashRing ring;
        check(ring.open().has_value() && ring.size() == capacity);
        check(!ring.metrics().erases && !ring.metrics().programmed_bytes);
        for (unsigned n = 514; n < 514 + wraps; ++n) {
            take(ring, n);
            fill(ring, n + capacity, n + capacity);
            check(ring.size() == capacity);
        }
    }
    FlashRing after;
    check(after.open().has_value() && after.size() == capacity);
    for (unsigned n = 514 + wraps; n < 514 + wraps + capacity; ++n) {
        take(after, n);
    }
    empty(after);
    check(after.open().has_value());
    empty(after);
}

void intermittent_delivery() {
    bytes.fill(0xff);
    erases.fill(0);
    programmed_bytes = 0;
    std::optional<FlashRing> ring;
    std::queue<Sample> pending;
    unsigned boot = 0, sequence = 0;
    const auto verify = [&] {
        check(ring->size() == pending.size());
        if (pending.empty()) {
            empty(*ring);
            return;
        }
        const auto item = ring->oldest();
        check(item && *item && **item == pending.front());
    };
    const auto reboot = [&] {
        ++boot;
        sequence = 0;
        check(ring.emplace().open().has_value());
        verify();
    };

    constexpr unsigned laps = 8, lap = 64 * slots;
    constexpr unsigned total = laps * lap + slots;
    unsigned wrap = lap;
    reboot();
    for (unsigned n = 1; n <= total; ++n) {
        auto value = sample(++sequence);
        value.boot = boot;
        check(ring->append(value).has_value());
        pending.push(value);
        verify();

        // Hold 64 readings before each physical wrap and 63 after.
        if (n >= wrap - slots) {
            if (n == wrap || n == wrap + 1) {
                reboot();
            }
            if (n < wrap + slots) {
                continue;
            }
            check(pending.size() == 127);
            reboot();
            wrap += lap;
        }
        while (!pending.empty()) {
            check(ring->acknowledge(pending.front().id()).has_value());
            pending.pop();
            verify();
        }
        if (n % lap == slots) {
            reboot();
        }
    }
    // Count calls at the partition boundary across all FlashRing lifetimes.
    for (const auto count : erases) {
        check(count == laps);
    }
    check(programmed_bytes == 12 + total * 60 + (total / slots - 1) * 24);
    std::printf("Flash ring model released %u readings over %u boots, %zu programmed bytes, "
                "%u erases in sector 0 and %u in each other sector.\n",
                total, boot, programmed_bytes, erases.front(), erases.back());
}

// Force an abrupt return on each mutating call. Even a fully programmed
// write can lose its return value. Reboot before inspecting the medium.
void cuts(std::initializer_list<unsigned> lengths, auto action) {
    const auto original = bytes;
    unsigned operation = 0;
    for (const auto length : lengths) {
        ++operation;
        const unsigned step = length == sector ? 64 * 8 : 1;
        for (unsigned bits = 0; bits <= length * 8; bits += step) {
            ++trials;
            bytes = original;
            action(Cut{operation, bits});
            check(!cut.operation);
        }
        // Torn programs can also leave noncontiguous subsets of bits.
        if (length != sector) {
            for (unsigned seed = 1; seed <= 16; ++seed) {
                ++trials;
                bytes = original;
                action(Cut{.operation = operation, .seed = seed});
                check(!cut.operation);
            }
        }
    }
    bytes = original;
}

void bootstrap_cuts() {
    bytes.fill(0xff);
    erases.fill(0);
    cuts({12}, [](Cut when) {
        FlashRing ring;
        cut = when;
        check(ring.open() == std::unexpected(Error::io));
        FlashRing after;
        check(after.open().has_value());
        empty(after);
        check(!erases.front());
        fill(after, 1, 1);
        check(after.open().has_value());
        take(after, 1);
    });

    // A second cut during the repair itself can lose either the bit or
    // the return value. The original 12 bytes must never be reprogrammed.
    FlashRing first;
    ++trials;
    cut = {1, 16};
    check(first.open() == std::unexpected(Error::io));
    const auto partial = bytes;
    bytes[100] = 0;
    check(first.open() == std::unexpected(Error::corrupt) && bytes[100] == 0);
    bytes = partial;
    cuts({4}, [&](Cut when) {
        FlashRing repair;
        cut = when;
        check(repair.open() == std::unexpected(Error::io));
        FlashRing after;
        check(after.open().has_value());
        empty(after);
        check(!erases.front() && !std::memcmp(bytes.data(), partial.data(), 12));
        fill(after, 1, slots + 1);
        check(after.open().has_value());
        for (unsigned n = 1; n <= slots + 1; ++n) {
            take(after, n);
        }
        empty(after);
    });

    // Consume the spare bit only for a torn first identity. A complete
    // legacy header, an untouched header and a malformed latch all differ.
    bytes[24] = 0xfc;
    check(first.open() == std::unexpected(Error::corrupt));
    bytes.fill(0xff);
    bytes[24] = 0xfe;
    check(first.open() == std::unexpected(Error::corrupt));
    bytes.fill(0xff);
    check(first.open().has_value());
    bytes[24] = 0xfe;
    check(first.open() == std::unexpected(Error::corrupt));

    bytes = partial;
    check(first.open().has_value());
    for (unsigned n = 1; n <= slots * 64 + 1; ++n) {
        fill(first, n, n);
        take(first, n);
    }
    check(first.open().has_value() && erases.front() == 1 && bytes[24] == 0xff);
    empty(first);
}

void interrupted_append(Cut when, unsigned last) {
    FlashRing ring;
    check(ring.open().has_value() && ring.size() == 2);
    cut = when;
    check(ring.append(sample(last + 1)) == std::unexpected(Error::io));
    check(ring.oldest() == std::unexpected(Error::unavailable));
    FlashRing after;
    check(after.open().has_value());
    check(after.size() == 2 || after.size() == 3);
    const bool committed = after.size() == 3;
    fill(after, last + 2, last + 2);
    take(after, last - 1);
    take(after, last);
    if (committed) {
        take(after, last + 1);
    }
    take(after, last + 2);
    empty(after);
    check(after.open().has_value());
    empty(after);
}

void record_cuts() {
    bytes.fill(0xff);
    FlashRing ring;
    check(ring.open().has_value());
    fill(ring, 1, 2);
    cuts({48, 4}, [](Cut when) { interrupted_append(when, 2); });
    cuts({4, 4}, [](Cut when) {
        FlashRing before;
        check(before.open().has_value());
        cut = when;
        check(before.acknowledge(sample(1).id()) == std::unexpected(Error::io));
        FlashRing after;
        check(after.open().has_value());
        if (after.size() == 2) {
            take(after, 1);
        }
        take(after, 2);
        empty(after);
    });
}

void rotation_cuts() {
    bytes.fill(0xff);
    FlashRing ring;
    check(ring.open().has_value());
    constexpr unsigned last = slots * 64;
    for (unsigned n = 1; n <= last; ++n) {
        fill(ring, n, n);
        if (n > 2) {
            take(ring, n - 2);
        }
        if (n == slots || n == last) {
            // Initially empty successor, then real reclamation at wraparound.
            cuts({4, 4, sector, 12, 4, 48, 4}, [n](Cut when) { interrupted_append(when, n); });
            if (n == last) {
                const auto full = bytes;
                for (unsigned stride = 2; stride <= 20; ++stride) {
                    ++trials;
                    interrupted_append({3, 0, stride}, n);
                    bytes = full;
                }
            }
        }
    }
}

void capacity_cuts() {
    bytes.fill(0xff);
    FlashRing setup;
    check(setup.open().has_value());
    constexpr unsigned last = 64 * slots;
    constexpr unsigned first = slots + 2;
    fill(setup, 1, setup.capacity());
    for (unsigned n = 1; n <= slots; ++n) {
        take(setup, n);
        fill(setup, setup.capacity() + n, setup.capacity() + n);
    }
    // One vacancy. The next append must recycle the first physical sector.
    take(setup, first - 1);
    const auto original = bytes;
    const auto interrupt = [](Cut when) {
        FlashRing ring;
        check(ring.open().has_value() && ring.size() == ring.capacity() - 1);
        head(ring, first);
        ++trials;
        cut = when;
        check(ring.append(sample(last + 1)) == std::unexpected(Error::io) && !cut.operation);
    };
    const auto drain = [](bool committed) {
        FlashRing after;
        check(after.open().has_value() && after.size() == after.capacity() - 1 + committed);
        if (!committed) {
            fill(after, last + 2, last + 2);
        }
        check(after.append(sample(last + 3)) == std::unexpected(Error::full));
        for (unsigned n = first; n <= last; ++n) {
            take(after, n);
        }
        take(after, committed ? last + 1 : last + 2);
        empty(after);
    };

    // Sample each operation at high occupancy. rotation_cuts sweeps the bit prefixes.
    for (const auto when : {Cut{1, 17}, Cut{2, 1}, Cut{3, 512}, Cut{4, 53},
                            Cut{5, 0}, Cut{6, 107}, Cut{7, 0}, Cut{7, 1}}) {
        bytes = original;
        interrupt(when);
        drain(when.operation == 7 && when.bits);
    }
    // The durable reclaim latch survives an indeterminate erase. Retrying
    // skips the two reclaim writes, so the erase is now operation one.
    for (const auto fault : {Erase::zeros, Erase::noise}) {
        for (const auto retry : {Cut{1, 512}, Cut{2, 53}, Cut{3, 0}, Cut{4, 107}, Cut{5, 1}}) {
            bytes = original;
            interrupt({.operation = 3, .erase = fault});
            interrupt(retry);
            drain(retry.operation == 5);
        }
    }
    // New identity already durable. Cut the predecessor's final bit again
    // during open(), both before and after it reaches the medium.
    for (unsigned bits : {0u, 1u}) {
        bytes = original;
        interrupt({5, 0});
        FlashRing recovery;
        ++trials;
        cut = {1, bits};
        check(recovery.open() == std::unexpected(Error::io) && !cut.operation);
        drain(false);
    }
}

void burned_slots() {
    bytes.fill(0xff);
    FlashRing ring;
    check(ring.open().has_value());
    fill(ring, 1, ring.capacity());
    take(ring, 1);
    for (unsigned i = 0; i < slots; ++i) {
        ++trials;
        // First append rotates, then each cut burns one uncommitted slot.
        cut = {i ? 1u : 6u, 13};
        check(ring.append(sample(5000 + i)) == std::unexpected(Error::io));
        check(ring.open().has_value());
    }
    check(ring.size() == ring.capacity() - 1);
    check(ring.append(sample(6000)) == std::unexpected(Error::full));
    for (unsigned n = 2; n <= slots; ++n) {
        take(ring, n);
    }
    fill(ring, 6000, 6000);
    check(ring.open().has_value());
    for (unsigned n = slots + 1; n <= ring.capacity(); ++n) {
        take(ring, n);
    }
    take(ring, 6000);
    empty(ring);
}

void corruption() {
    bytes.fill(0xff);
    FlashRing ring;
    part.encrypted = true;
    check(ring.open() == std::unexpected(Error::unavailable));
    part.encrypted = false;
    bytes.back() = 0x42;
    check(ring.open() == std::unexpected(Error::corrupt) && bytes.back() == 0x42);
    bytes.back() = 0xff;
    read_error = true;
    check(ring.open() == std::unexpected(Error::io));
    read_error = false;
    check(ring.open().has_value());
    fill(ring, 1, 64);
    const auto original = bytes;
    for (const unsigned offset : {0u, 4u, 8u, 24u, 64u, 103u, 108u, 64u + 56u, 4096u, 4120u, 4164u}) {
        bytes[offset] ^= 1;
        FlashRing after;
        check(after.open() == std::unexpected(Error::corrupt));
        check(!after.metrics().programmed_bytes && !after.metrics().erases);
        bytes = original;
    }
    read_error = true;
    check(ring.oldest() == std::unexpected(Error::io));
    read_error = false;
    head(ring, 1);
    take(ring, 1);
    take(ring, 2);
    // A damaged retired payload is harmless. Damage to the retirement
    // order or any pending payload still stops recovery before any write.
    bytes[64] ^= 1;
    check(ring.open().has_value() && ring.size() == 62);
    head(ring, 3);
    bytes[64 + 56] |= 1;
    check(ring.open() == std::unexpected(Error::corrupt));
    bytes[64 + 56] ^= 1;
    bytes[3 * 64] ^= 1;
    check(ring.open() == std::unexpected(Error::corrupt));
}

}  // namespace

const esp_partition_t* esp_partition_find_first(int type, int subtype, const char* label) {
    check(type == ESP_PARTITION_TYPE_DATA && subtype == 0x40 && label == std::string_view{"outbox"});
    return &part;
}

int esp_partition_read(const esp_partition_t* p, std::size_t offset, void* dest, std::size_t length) {
    check(p == &part && offset + length <= bytes.size());
    if (read_error) {
        return -1;
    }
    std::memcpy(dest, bytes.data() + offset, length);
    return ESP_OK;
}

int esp_partition_write(const esp_partition_t* p, std::size_t offset, const void* input, std::size_t length) {
    check(p == &part && offset + length <= bytes.size() && offset % 4 == 0 && length % 4 == 0);
    const auto source = static_cast<const Byte*>(input);
    const bool lost = cut.operation && !--cut.operation;
    check(!lost || (cut.erase == Erase::partial && !cut.erase_stride));
    if (!lost) {
        programmed_bytes += length;
    }
    auto mask_state = cut.seed;
    for (std::size_t i = 0; i < length; ++i) {
        check(bytes[offset + i] == 0xff);
        if (lost && cut.seed) {
            mask_state = 1664525u * mask_state + 1013904223u;
            bytes[offset + i] = Byte(source[i] | (mask_state >> 24));
        } else if (!lost || i * 8 < cut.bits) {
            const unsigned mask = lost && i * 8 + 8 > cut.bits ? 0xffu << (cut.bits % 8) : 0;
            bytes[offset + i] = Byte(source[i] | mask);
        }
    }
    return lost ? -1 : ESP_OK;
}

int esp_partition_erase_range(const esp_partition_t* p, std::size_t offset, std::size_t length) {
    check(p == &part && offset + length <= bytes.size() && offset % sector == 0 && length == sector);
    const bool lost = cut.operation && !--cut.operation;
    if (!lost) {
        ++erases[offset / sector];
    }
    if (lost && cut.erase == Erase::zeros) {
        std::memset(bytes.data() + offset, 0, length);
    } else if (lost && cut.erase == Erase::noise) {
        for (std::size_t i = 0; i < length; ++i) {
            bytes[offset + i] = Byte(i * 101 + 53);
        }
    } else if (lost && cut.erase_stride) {
        for (std::size_t i = 0; i < length * 8; i += cut.erase_stride) {
            bytes[offset + i / 8] |= Byte(1u << (i % 8));
        }
    } else {
        std::memset(bytes.data() + offset, 0xff, lost ? cut.bits / 8 : length);
    }
    return lost ? -1 : ESP_OK;
}

int main() {
    steady_full_wrap();
    intermittent_delivery();
    bootstrap_cuts();
    record_cuts();
    rotation_cuts();
    capacity_cuts();
    burned_slots();
    corruption();
    std::printf("Flash ring passed capacity, three full wraps, corruption and %u simulated power cuts.\n",
                trials);
}
