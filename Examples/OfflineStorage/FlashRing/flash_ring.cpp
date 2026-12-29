#include "flash_ring.hpp"

#include <algorithm>
#include <bit>
#include <cstddef>
#include <cstdint>
#include <span>

namespace offline {
namespace {

// Only for an unencrypted, dedicated partition on this bench.
static_assert(std::endian::native == std::endian::little);
using Word = std::uint32_t;
constexpr unsigned sector_bytes = 4096;
constexpr unsigned sectors = 64;
constexpr unsigned slots = 63;
constexpr Word erased = UINT32_MAX;
constexpr Word set = erased - 1;
constexpr Word format = 0x01474e52;  // RNG, version 1

// Intent can tear. The second, independent word flips a single bit.
// A retry after a partial intent programs only the still-erased latch.
struct Mark {
    Word intent;
    Word latch;

    bool valid() const {
        return latch == erased || (latch == set && intent != erased);
    }
};

struct Identity {
    Word magic, serial, inverse;
};

struct Header {
    Identity id;
    Mark reclaim;
    Word finished;
    Word repaired_first;
};

struct Slot {
    Block payload;
    Word commit;
    Mark ack;
    Word reserved;
};
static_assert(sizeof(Word) == 4 && sizeof(Identity) == 12 && sizeof(Header) == 28);
static_assert(sizeof(Slot) * (slots + 1) == sector_bytes);

constexpr unsigned base(unsigned serial) {
    return ((serial - 1) % sectors) * sector_bytes;
}

constexpr unsigned position(unsigned index) {
    return (index / slots) * sector_bytes + (1 + index % slots) * sizeof(Slot);
}

bool blank(std::span<const std::byte> bytes) {
    return std::ranges::all_of(bytes, [](auto b) { return b == std::byte{0xff}; });
}

bool matches(const Identity& id, unsigned address) {
    return id.magic == format && id.serial && id.inverse == ~id.serial && base(id.serial) == address;
}

bool read(const esp_partition_t* part, unsigned offset, auto& value) {
    return esp_partition_read(part, offset, &value, sizeof(value)) == ESP_OK;
}

constexpr Identity first_id{format, 1, ~1u};

bool could_be_first(const Identity& id) {
    return (id.magic & format) == format && (id.serial & 1u) && (id.inverse & ~1u) == ~1u;
}

bool untouched(const Identity& id) {
    return id.magic == erased && id.serial == erased && id.inverse == erased;
}

bool read_header(const esp_partition_t* part, unsigned offset, Header& header) {
    if (!read(part, offset, header)) {
        return false;
    }
    // Only sector zero can have a torn first identity sealed by a fresh bit.
    // Defer validation of retained sectors until we know the erase victim.
    if (!offset && header.repaired_first == set && could_be_first(header.id) &&
        !untouched(header.id) && !matches(header.id, offset)) {
        header.id = first_id;
        header.repaired_first = erased;
    }
    return true;
}

enum class State { free, torn, pending, retired };
using Entry = std::expected<State, Error>;

Entry inspect(const Slot& slot) {
    if (slot.reserved != erased || !slot.ack.valid()) {
        return std::unexpected(Error::corrupt);
    }
    if (slot.commit == erased) {
        if (slot.ack.intent != erased) {
            return std::unexpected(Error::corrupt);
        }
        return blank(slot.payload) ? State::free : State::torn;
    }
    // Keep checking the markers and FIFO order of released records. Their
    // bodies are no longer needed to deliver the remaining queue.
    if (slot.ack.latch == set) {
        return State::retired;
    }
    // Commit programming only starts after a complete body write. A cut
    // during that marker can leave a valid row whose success was never seen.
    if (!decode(slot.payload)) {
        return std::unexpected(Error::corrupt);
    }
    return State::pending;
}

}  // namespace

std::uint32_t FlashRing::capacity() const {
    return (sectors - 1) * slots;
}

Status FlashRing::program(unsigned offset, const void* source, unsigned bytes) {
    if (esp_partition_write(partition_, offset, source, bytes) != ESP_OK) {
        return std::unexpected(Error::io);
    }
    metrics_.programmed_bytes += bytes;
    return {};
}

Status FlashRing::mark(unsigned offset, bool started) {
    if (!started) {
        const Word intent = 0;
        if (auto result = program(offset, &intent, sizeof(Word)); !result) {
            return result;
        }
    }
    return program(offset + sizeof(Word), &set, sizeof(Word));
}

Status FlashRing::finish(unsigned serial) {
    return program(base(serial) + offsetof(Header, finished), &set, sizeof(Word));
}

Status FlashRing::install(unsigned serial) {
    const auto address = base(serial);
    if (esp_partition_erase_range(partition_, address, sector_bytes) != ESP_OK) {
        return std::unexpected(Error::io);
    }
    ++metrics_.erases;
    const Identity id{format, serial, ~serial};
    return program(address, &id, sizeof(id));
}

Status FlashRing::open() {
    ready_ = false;
    serial_ = used_ = head_ = count_ = 0;
    partition_ = esp_partition_find_first(ESP_PARTITION_TYPE_DATA, static_cast<esp_partition_subtype_t>(0x40),
                                           "outbox");
    if (!partition_ || partition_->address != 0x320000 || partition_->size != sectors * sector_bytes ||
        partition_->erase_size != sector_bytes || partition_->encrypted || partition_->readonly) {
        return std::unexpected(Error::unavailable);
    }
    const auto result = recover();
    ready_ = result.has_value();
    return result;
}

Status FlashRing::recover() {
    Header newest{};
    for (unsigned offset = 0; offset < partition_->size; offset += sector_bytes) {
        Header header{};
        if (!read_header(partition_, offset, header)) {
            return std::unexpected(Error::io);
        }
        if (matches(header.id, offset) && header.id.serial > serial_) {
            serial_ = header.id.serial;
            newest = header;
        }
    }

    // Only blank media or an interrupted first identity can bootstrap here.
    // Never reformat a partition just because we couldn't find a valid sector.
    if (serial_ < sectors) {
        unsigned offset = serial_ * sector_bytes;
        bool torn_first = false;
        if (!serial_) {
            Identity raw{};
            if (!read(partition_, 0, raw)) {
                return std::unexpected(Error::io);
            }
            if (!could_be_first(raw)) {
                return std::unexpected(Error::corrupt);
            }
            torn_first = !untouched(raw);
            offset = sizeof(raw);
        } else if (newest.reclaim.latch == set) {
            offset += sector_bytes;
        }
        Block scratch{};
        while (offset < partition_->size) {
            const unsigned length = std::min<unsigned>(scratch.size(), partition_->size - offset);
            if (esp_partition_read(partition_, offset, scratch.data(), length) != ESP_OK) {
                return std::unexpected(Error::io);
            }
            if (!blank(std::span{scratch}.first(length))) {
                return std::unexpected(Error::corrupt);
            }
            offset += length;
        }
        if (!serial_) {
            serial_ = 1;
            // No predecessor can authorize an erase here. The full blank
            // scan established that the selected target is still erased.
            if (torn_first) {
                return program(offsetof(Header, repaired_first), &set, sizeof(set));
            }
            return program(0, &first_id, sizeof(first_id));
        }
    }

    // A durable reclaim latch on the last sector authorizes discarding
    // exactly its successor, even if the erase tore through the old header.
    const unsigned keep = sectors - unsigned(newest.reclaim.latch == set);
    const unsigned first = serial_ > keep ? serial_ - keep + 1 : 1;
    bool interrupted_finish = false;
    for (unsigned serial = first; ; ++serial) {
        Header header{};
        if (!read_header(partition_, base(serial), header)) {
            return std::unexpected(Error::io);
        }
        if (!matches(header.id, base(serial)) || header.id.serial != serial ||
            header.repaired_first != erased || !header.reclaim.valid()) {
            return std::unexpected(Error::corrupt);
        }
        if (serial == serial_) {
            if (header.finished != erased) {
                return std::unexpected(Error::corrupt);
            }
        } else {
            if (header.reclaim.latch != set) {
                return std::unexpected(Error::corrupt);
            }
            if (serial + 1 == serial_ && header.finished == erased) {
                interrupted_finish = true;
            } else if (header.finished != set) {
                return std::unexpected(Error::corrupt);
            }
        }

        used_ = 0;
        for (unsigned i = 0; i < slots; ++i) {
            const unsigned index = ((serial - 1) % sectors) * slots + i;
            Slot slot{};
            if (!read(partition_, position(index), slot)) {
                return std::unexpected(Error::io);
            }
            const auto state = inspect(slot);
            if (!state) {
                return std::unexpected(state.error());
            }
            if (*state == State::free) {
                continue;
            }
            if (i != used_ || (*state == State::retired && count_)) {
                return std::unexpected(Error::corrupt);
            }
            ++used_;
            if (*state == State::pending) {
                if (!count_) {
                    head_ = index;
                }
                ++count_;
            }
        }
        if (header.reclaim.intent != erased && used_ != slots) {
            return std::unexpected(Error::corrupt);
        }
        if (serial == serial_) {
            break;
        }
    }
    if (count_ > capacity() || (interrupted_finish && used_)) {
        return std::unexpected(Error::corrupt);
    }
    if (interrupted_finish) {
        return finish(serial_ - 1);
    }
    return {};
}

Status FlashRing::rotate() {
    // A torn slot consumes space until the sector is recycled. Repeated
    // interruptions can leave fewer free slots than the advertised capacity.
    if (count_ && head_ / slots == serial_ % sectors) {
        return std::unexpected(Error::full);
    }
    if (serial_ == UINT32_MAX) {
        return std::unexpected(Error::unavailable);
    }
    Header header{};
    if (!read_header(partition_, base(serial_), header)) {
        return std::unexpected(Error::io);
    }
    if (!matches(header.id, base(serial_)) || header.id.serial != serial_ ||
        header.repaired_first != erased || !header.reclaim.valid() || header.finished != erased) {
        return std::unexpected(Error::corrupt);
    }
    if (header.reclaim.latch == erased) {
        if (auto result = mark(base(serial_) + offsetof(Header, reclaim),
                               header.reclaim.intent != erased); !result) {
            return result;
        }
    }
    if (auto result = install(serial_ + 1); !result) {
        return result;
    }
    if (auto result = finish(serial_); !result) {
        return result;
    }
    ++serial_;
    used_ = 0;
    return {};
}

Status FlashRing::append(const Sample& sample) {
    if (!ready_) {
        return std::unexpected(Error::unavailable);
    }
    if (!valid(sample)) {
        return std::unexpected(Error::invalid);
    }
    if (count_ == capacity()) {
        return std::unexpected(Error::full);
    }
    if (used_ == slots) {
        if (auto result = rotate(); !result) {
            ready_ = result.error() == Error::full;
            return result;
        }
    }
    const unsigned index = ((serial_ - 1) % sectors) * slots + used_;
    const auto payload = encode(sample);
    const Word commit = 0;
    if (!program(position(index), payload.data(), payload.size()) ||
        !program(position(index) + offsetof(Slot, commit), &commit, sizeof(Word))) {
        ready_ = false;
        return std::unexpected(Error::io);
    }
    if (!count_) {
        head_ = index;
    }
    ++count_;
    ++used_;
    return {};
}

Next FlashRing::oldest() {
    if (!ready_) {
        return std::unexpected(Error::unavailable);
    }
    if (!count_) {
        return std::nullopt;
    }
    Slot slot{};
    if (!read(partition_, position(head_), slot)) {
        return std::unexpected(Error::io);
    }
    if (inspect(slot) != State::pending) {
        return std::unexpected(Error::corrupt);
    }
    return decode(slot.payload);
}

Status FlashRing::acknowledge(Id id) {
    const auto item = oldest();
    if (!item) {
        return std::unexpected(item.error());
    }
    if (!*item || (*item)->id() != id) {
        return std::unexpected(Error::stale);
    }
    const auto offset = position(head_) + offsetof(Slot, ack);
    Mark ack{};
    if (!read(partition_, offset, ack)) {
        return std::unexpected(Error::io);
    }
    if (auto result = mark(offset, ack.intent != erased); !result) {
        ready_ = false;
        return result;
    }
    --count_;
    if (!count_) {
        return {};
    }
    ready_ = false;
    for (unsigned i = 1; i < sectors * slots; ++i) {
        head_ = (head_ + 1) % (sectors * slots);
        Slot slot{};
        if (!read(partition_, position(head_), slot)) {
            return std::unexpected(Error::io);
        }
        const auto state = inspect(slot);
        if (state == State::pending) {
            ready_ = true;
            return {};
        }
        if (state != State::torn) {
            break;
        }
    }
    return std::unexpected(Error::corrupt);
}

}  // namespace offline
