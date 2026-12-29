#include "little_fs.hpp"

#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <source_location>
#include <string_view>

using namespace offline;

namespace {

void require(bool ok, std::source_location here = std::source_location::current()) {
    if (!ok) {
        std::fprintf(stderr, "LittleFs check failed at line %u\n", here.line());
        std::exit(1);
    }
}

constexpr esp_partition_t fixture{256 * 1024, 4096};
auto partition = fixture;
std::array<std::byte, fixture.size> bytes;
Metrics writes;
int calls, cut = -1;
bool off;
enum class Tear { before, first, half, after } tear;

std::size_t allowed(std::size_t size) {
    if (calls++ != cut) {
        return size;
    }
    off = true;
    switch (tear) {
    case Tear::before: return 0;
    case Tear::first: return 1;
    case Tear::half: return size / 2;
    case Tear::after: return size;
    }
    std::abort();
}

Sample sample(unsigned n) {
    return {.boot = n / 317 + 1, .time_ms = std::uint64_t(n) * 5'000, .destination = 3,
            .sequence = n % 317 + 1, .temp_mc = -285, .rh_milli = 12345, .ppm = 450};
}

void empty(LittleFs& queue) {
    require(queue.size() == 0);
    require(queue.oldest() == Next{std::nullopt});
    require(queue.acknowledge(sample(0).id()) == std::unexpected(Error::stale));
}

void consume(LittleFs& queue, unsigned index) {
    require(queue.oldest() == Next{sample(index)});
    require(queue.acknowledge(sample(index).id()).has_value());
}

void full_and_wrap() {
    bytes.fill(std::byte{255});
    writes = {};
    std::uint32_t capacity;
    {
        LittleFs queue;
        require(queue.append(sample(0)) == std::unexpected(Error::unavailable));
        require(queue.open().has_value());
        empty(queue);
        require(queue.append({}) == std::unexpected(Error::invalid));
        capacity = queue.capacity();
        for (unsigned i = 0; i < capacity; ++i) {
            require(queue.append(sample(i)).has_value());
        }
        require(queue.append(sample(capacity)) == std::unexpected(Error::full));
        require(queue.acknowledge(sample(1).id()) == std::unexpected(Error::stale));
        require(queue.metrics().erases == writes.erases && queue.metrics().programmed_bytes == writes.programmed_bytes);
        std::printf("Simulated LittleFs fill %u programmed=%llu erases=%llu\n", capacity,
                    static_cast<unsigned long long>(writes.programmed_bytes),
                    static_cast<unsigned long long>(writes.erases));
        consume(queue, 0);
        require(queue.append(sample(capacity)).has_value());
    }
    {
        LittleFs queue;
        require(queue.open().has_value() && queue.size() == capacity);
        for (unsigned i = 1; i <= capacity; ++i) {
            consume(queue, i);
            require(queue.append(sample(capacity + i)).has_value());
        }
    }
    {
        LittleFs queue;
        require(queue.open().has_value() && queue.size() == capacity);
        for (unsigned i = capacity + 1; i <= 2 * capacity; ++i) {
            consume(queue, i);
        }
        empty(queue);
    }
    LittleFs queue;
    require(queue.open().has_value());
    empty(queue);
}

void compare_backlogs() {
    for (const auto depth : {0u, 96u}) {
        bytes.fill(std::byte{255});
        LittleFs queue;
        require(queue.open().has_value());
        const auto before = queue.metrics();
        for (unsigned n = 0; n < 512; ++n) {
            require(queue.append(sample(n)).has_value());
            if (n >= depth) {
                consume(queue, n - depth);
            }
        }
        for (unsigned n = 512 - depth; n < 512; ++n) {
            consume(queue, n);
        }
        empty(queue);
        const auto after = queue.metrics();
        std::printf("Simulated LittleFs 512 admissions + receipts, depth %u programmed=%llu erases=%llu\n", depth,
                    static_cast<unsigned long long>(after.programmed_bytes - before.programmed_bytes),
                    static_cast<unsigned long long>(after.erases - before.erases));
    }
}

void reject_damaged() {
    bytes.fill(std::byte{255});
    bytes.back() = std::byte{};
    LittleFs queue;
    const auto old = bytes;
    require(queue.open() == std::unexpected(Error::corrupt));
    require(bytes == old && queue.metrics().erases == 0);

    bytes.fill(std::byte{255});
    {
        LittleFs writing;
        require(writing.open().has_value());
        for (unsigned n = 0; n < 20; ++n) {
            require(writing.append(sample(n)).has_value());
        }
    }
    // Find every complete copy outside metadata, including superseded ones.
    const auto needle = encode(sample(19));
    auto pos = bytes.begin();
    unsigned found{};
    while ((pos = std::search(pos, bytes.end(), needle.begin(), needle.end())) != bytes.end()) {
        pos[17] ^= std::byte{1};
        ++pos;
        ++found;
    }
    require(found > 0);
    const auto damaged = bytes;
    require(queue.open() == std::unexpected(Error::corrupt));
    require(queue.oldest() == std::unexpected(Error::unavailable));
    require(bytes == damaged);
}

void first_open() {
    bytes.fill(std::byte{255});
    calls = 0;
    for (unsigned i = 0; i < 3; ++i) {
        partition = fixture;
        partition.readonly = i == 0;
        partition.encrypted = i == 1;
        if (i == 2) {
            partition.address += 4096;
        }
        LittleFs queue;
        require(queue.open() == std::unexpected(Error::unavailable) && calls == 0);
    }
    partition = fixture;

    // Cut the initial format and tag writes. Refuse a nonblank image
    // without a valid tag, even when the underlying filesystem mounts.
    unsigned resumed{}, refused{};
    for (auto failure : {Tear::before, Tear::first, Tear::half, Tear::after}) {
        for (int step = 0; ; ++step) {
            bytes.fill(std::byte{255});
            tear = failure;
            calls = 0;
            cut = step;
            {
                LittleFs store;
                const auto status = store.open();
                require(status.has_value() == !off);
            }
            cut = -1;
            if (!off) {
                break;
            }
            off = false;
            const auto original = bytes;
            LittleFs restored;
            calls = 0;
            if (const auto status = restored.open(); status) {
                ++resumed;
                empty(restored);
                require(restored.append(sample(0)).has_value());
                consume(restored, 0);
            } else {
                ++refused;
                require(status.error() == Error::corrupt && !calls && bytes == original);
                require(restored.append(sample(0)) == std::unexpected(Error::unavailable));
                require(restored.open() == std::unexpected(Error::corrupt) && !calls && bytes == original);
            }
        }
    }
    require(resumed && refused);
    std::printf("LittleFs interrupted first open: %u reopened, %u refused without modification\n", resumed, refused);
}

void interrupt(unsigned start, unsigned end, bool append) {
    bytes.fill(std::byte{255});
    {
        LittleFs writing;
        require(writing.open().has_value());
        for (unsigned i = 0; i < end; ++i) {
            require(writing.append(sample(i)).has_value());
        }
        for (unsigned i = 0; i < start; ++i) {
            consume(writing, i);
        }
    }
    const auto seed = bytes;
    unsigned attempts{};
    for (auto failure : {Tear::before, Tear::first, Tear::half, Tear::after}) {
        for (int step = 0; ; ++step) {
            bytes = seed;
            bool succeeded;
            {
                LittleFs queue;
                require(queue.open().has_value());
                tear = failure;
                calls = 0;
                cut = step;
                const auto result = append ? queue.append(sample(end)) : queue.acknowledge(sample(start).id());
                succeeded = result.has_value();
                if (!succeeded) {
                    require(queue.oldest() == std::unexpected(Error::unavailable));
                }
            }
            const bool stopped = off;
            cut = -1;
            off = false;
            LittleFs restored;
            require(restored.open().has_value());
            const auto before = end - start;
            const auto after = append ? before + 1 : before - 1;
            const bool changed = restored.size() == after;
            require(changed || (!succeeded && restored.size() == before));
            for (unsigned i = start + (changed && !append); i < end + (changed && append); ++i) {
                consume(restored, i);
            }
            empty(restored);
            require(restored.append(sample(end + 1)).has_value());
            consume(restored, end + 1);
            if (!stopped) {
                require(succeeded);
                break;
            }
            ++attempts;
        }
    }
    std::printf("LittleFs %s [%u,%u) passed %u power cuts\n", append ? "append" : "ack", start, end, attempts);
}

}  // namespace

const esp_partition_t* esp_partition_find_first(int type, int subtype, const char* name) {
    require(type == ESP_PARTITION_TYPE_DATA && subtype == 0x40 &&
            std::string_view{name} == "outbox");
    return &partition;
}

int esp_partition_read(const esp_partition_t*, std::size_t offset, void* data, std::size_t size) {
    require(offset + size <= partition.size);
    if (off) {
        return -1;
    }
    std::memcpy(data, bytes.data() + offset, size);
    return ESP_OK;
}

int esp_partition_write(const esp_partition_t*, std::size_t offset, const void* data, std::size_t size) {
    require(offset + size <= partition.size && offset % 16 == 0 && size % 16 == 0);
    if (off) {
        return -1;
    }
    const auto n = allowed(size);
    for (unsigned i = 0; i < n; ++i) {
        const auto value = static_cast<const std::byte*>(data)[i];
        require((bytes[offset + i] & value) == value);
        bytes[offset + i] = value;
    }
    writes.programmed_bytes += n;
    return off ? -1 : ESP_OK;
}

int esp_partition_erase_range(const esp_partition_t*, std::size_t offset, std::size_t size) {
    require(offset + size <= partition.size && offset % size == 0 && size == partition.erase_size);
    if (off) {
        return -1;
    }
    std::fill_n(bytes.data() + offset, allowed(size), std::byte{255});
    ++writes.erases;
    return off ? -1 : ESP_OK;
}

int main() {
    first_open();
    full_and_wrap();
    compare_backlogs();
    reject_damaged();
    interrupt(0, 0, true);
    interrupt(0, 5, true);
    interrupt(0, 79, true);
    interrupt(0, 80, true);
    interrupt(0, 2, false);
    interrupt(42, 160, false);  // The next cursor update compacts metadata.
    interrupt(79, 82, false);
    interrupt(12, 13, false);
}
