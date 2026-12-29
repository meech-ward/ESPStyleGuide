#include "trial.hpp"

#include <array>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <source_location>
#include <string_view>

namespace {

using namespace trial;
esp_partition_t part{0x320000, sectors * sector_size, sector_size, false, false};
std::array<unsigned char, sectors * sector_size> bytes;
unsigned step{}, stop{};
bool partial{};

void check(bool ok, std::source_location site = std::source_location::current()) {
    if (!ok) {
        std::fprintf(stderr, "Restart test failed at line %u, operation %u of %u\n", site.line(), step, stop);
        std::exit(EXIT_FAILURE);
    }
}

void exercise() {
    bytes.fill(0xff);
    part.readonly = true;
    check(!outbox());
    part.readonly = false;
    check(outbox() == &part);
    bytes.back() = 0;
    check(seed(part) == std::unexpected(Fault::occupied) && !step);
    bytes.back() = 0xff;

    offline::FlashRing ring;
    check(prime(ring, part, [] {}).has_value());
    check(seed(part) == std::unexpected(Fault::occupied));
    unsigned serial = sectors;
    constexpr std::array outcomes{Phase::before, Phase::intent, Phase::reclaim, Phase::erased_header,
                                  Phase::installed, Phase::finished, Phase::finished, Phase::finished};
    for (unsigned i = 0; i < 80; ++i) {
        stop = i % outcomes.size();
        step = 0;
        partial = i % 16 == 14;  // Half the next payload can land before the reset.
        const unsigned count = stop == 7 ? slots + 1 : slots;
        if (stop) {
            check(ring.append(sample(serial, slots + 1)) == std::unexpected(offline::Error::io));
            check(step == stop);
        }
        check(observe(part, serial) == outcomes[stop]);
        const auto phase = outcomes[stop];
        stop = 0;
        partial = false;
        offline::FlashRing boot;
        check(boot.open().has_value() && boot.size() == count);
        check(verify(boot, serial, phase).has_value());
        if (i == 79) {
            check(boot.open().has_value() && !boot.size());
            break;
        }
        const auto next = arm(boot, part, serial, phase);
        const bool installed = phase == Phase::installed || phase == Phase::finished;
        check(next && *next == serial + 1u + installed);
        serial = *next;
        check(ring.open().has_value() && ring.size() == slots);
    }
}

}  // namespace

const esp_partition_t* esp_partition_find_first(int type, int subtype, const char* label) {
    check(type == ESP_PARTITION_TYPE_DATA && subtype == 0x40 && std::string_view{label} == "outbox");
    return &part;
}

int esp_partition_read(const esp_partition_t* p, std::size_t offset, void* dest, std::size_t n) {
    check(p == &part && offset + n <= bytes.size());
    std::memcpy(dest, bytes.data() + offset, n);
    return ESP_OK;
}

int esp_partition_write(const esp_partition_t* p, std::size_t offset, const void* data, std::size_t n) {
    check(p == &part && offset + n <= bytes.size() && n % 4 == 0);
    const bool cut = ++step == stop;
    for (std::size_t i = 0; i < n; ++i) {
        check(bytes[offset + i] == 0xff);
    }
    std::memcpy(bytes.data() + offset, data, cut && partial ? n / 2 : n);
    return cut ? -1 : ESP_OK;
}

int esp_partition_erase_range(const esp_partition_t* p, std::size_t offset, std::size_t n) {
    check(p == &part && offset % sector_size == 0 && n == sector_size && offset + n <= bytes.size());
    std::memset(bytes.data() + offset, 0xff, n);
    return ++step == stop ? -1 : ESP_OK;
}

int main() {
    exercise();
    std::puts("Restart fixture recovered and verified 80 simulated turns across all six header states.");
}
