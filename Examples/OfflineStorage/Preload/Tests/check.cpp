#include "preload.hpp"

#include <algorithm>
#include <array>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <source_location>
#include <string_view>

namespace {

constexpr esp_partition_t partition{0x320000, 64 * 4096, 4096, false, false};
std::array<unsigned char, partition.size> bytes;
unsigned opens{}, changes{};
bool fail_write{};

void check(bool condition, std::source_location site = std::source_location::current()) {
    if (!condition) {
        std::fprintf(stderr, "Preload check failed at line %u\n", site.line());
        std::exit(EXIT_FAILURE);
    }
}

void refuse(std::string_view line, std::string_view reason) {
    const auto before = changes;
    const auto result = preload::fill(line, [] {});
    check(!result && result.error().reason == reason && result.error().confirmed == 0);
    check(changes == before);
}

}  // namespace

const esp_partition_t* esp_partition_find_first(int type, int subtype, const char* label) {
    ++opens;
    check(type == ESP_PARTITION_TYPE_DATA && subtype == 0x40 && std::string_view{label} == "outbox");
    return &partition;
}

int esp_partition_read(const esp_partition_t* part, std::size_t offset, void* out, std::size_t size) {
    check(part == &partition && offset <= bytes.size() && size <= bytes.size() - offset);
    std::memcpy(out, bytes.data() + offset, size);
    return ESP_OK;
}

int esp_partition_write(const esp_partition_t* part, std::size_t offset, const void* in, std::size_t size) {
    check(part == &partition && offset <= bytes.size() && size <= bytes.size() - offset);
    if (fail_write) {
        return -1;
    }
    ++changes;
    for (std::size_t i = offset; i < offset + size; ++i) {
        check(bytes[i] == 0xff);
    }
    std::memcpy(bytes.data() + offset, in, size);
    return ESP_OK;
}

int esp_partition_erase_range(const esp_partition_t* part, std::size_t offset, std::size_t size) {
    check(part == &partition && offset <= bytes.size() && size <= bytes.size() - offset);
    check(offset % part->erase_size == 0 && size == part->erase_size);
    ++changes;
    std::fill_n(bytes.data() + offset, size, 0xff);
    return ESP_OK;
}

int main() {
    bytes.fill(0xff);
    for (const auto line : {
             "", "fill abcd0123456789ef 1", "FILL abcd0123456789ef", "FILL abcd0123456789ef ",
             "FILL 0000000000000000 1", "FILL ABCD0123456789ef 1", "FILL abcd0123456789eg 1",
             "FILL abcd0123456789e 11", "FILL abcd0123456789ef0 1", "FILL abcd0123456789ef 0",
             "FILL abcd0123456789ef 01", "FILL abcd0123456789ef -1", "FILL abcd0123456789ef +1",
             "FILL abcd0123456789ef 3970", "FILL abcd0123456789ef 10000", "FILL abcd0123456789ef 1 ",
             "FILL abcd0123456789ef  1", "FILL abcd0123456789ef 1\r", "FILL abcd0123456789ef 1x"}) {
        refuse(line, "command");
    }
    check(opens == 0);

    constexpr auto one = "FILL 0000000000000001 1";
    bytes.back() = 0;
    refuse(one, "open");
    bytes.fill(0xff);
    unsigned pauses{};
    const auto full = preload::fill("FILL abcd0123456789ef 3969", [&] { ++pauses; });
    constexpr std::uint64_t boot = 0xabcd0123456789ef;
    check(full && full->boot == boot && full->count == 3969 && pauses == 3969 / 16);
    refuse(one, "nonempty");

    offline::FlashRing ring;
    check(ring.open() && ring.capacity() == 3969 && ring.size() == ring.capacity());
    for (unsigned i = 1; i <= 3969; ++i) {
        const auto reading = ring.oldest();
        check(reading && *reading);
        const auto& sample = **reading;
        check(sample.boot == boot && sample.sequence == i && sample.time_ms == i * 5000);
        check(sample.destination == 0x456789abcdef0123 && sample.ppm == 400 + i % 700);
        check(sample.temp_mc == 20000 + int(i % 1000) && sample.rh_milli == 40000 + i % 5000);
        check(ring.acknowledge({boot, i}).has_value());
    }
    check(ring.open() && !ring.size());
    check(preload::fill(one, [] {}).has_value());
    check(ring.open() && ring.size() == 1);
    refuse(one, "nonempty");

    bytes.fill(0xff);
    const auto partial = preload::fill("FILL 0000000000000001 17", [] { fail_write = true; });
    check(!partial && std::string_view{partial.error().reason} == "append" && partial.error().confirmed == 16);
    fail_write = false;
    check(ring.open() && ring.size() == 16);
    refuse(one, "nonempty");

    bytes.fill(0xff);
    // Damage a committed payload other than the head just before the final rescan.
    const auto bad = preload::fill("FILL ffffffffffffffff 16", [] { bytes[16 * 64] ^= 1; });
    check(!bad && std::string_view{bad.error().reason} == "verify" && bad.error().confirmed == 16);
    refuse(one, "open");
    std::puts("Preload passed command guards, refusal, 3969 ordered samples, interrupted append and rescan");
}
