#pragma once

#include "receipt.hpp"
#include "vectors.hpp"

namespace exercise {
using namespace receipt;

// Public interoperability fixture only. Both roles run locally, without a radio.
constexpr Pair owners{.writer = 11, .recorder = 22, .epoch = 3};
constexpr Key public_key = [] {
    Key key{};
    for (unsigned i = 0; i < key.size(); ++i) {
        key[i] = static_cast<std::uint8_t>(i + 1);
    }
    return key;
}();
constexpr Enrollment grant{owners, public_key};

enum class Write { normal, fail_before, fail_after };

template<class T>
struct Memory {
    Record<T> saved;
    unsigned writes{};
    Write next = Write::normal;
    bool uncertain{};

    [[nodiscard]] std::optional<Record<T>> load() const {
        if (uncertain) {
            return std::nullopt;
        }
        return saved;
    }

    [[nodiscard]] bool commit(const Record<T>& candidate) {
        if (uncertain) {
            return false;
        }
        ++writes;
        if (next != Write::fail_before) {
            saved = candidate;
        }
        uncertain = next != Write::normal;
        return !uncertain;
    }
};

[[nodiscard]] inline Memory<delivery::Outbox> writer() {
    return {{owners, {.run = 7, .used = 2, .values = {1, 0}}}};
}

[[nodiscard]] inline Memory<delivery::Ledger> recorder() {
    return {{owners, {.run = 7}}};
}

// Lose the first receipt and reconstruct both owners from their saved copies.
[[nodiscard]] inline bool round_trip() {
    auto queue = writer();
    auto book = recorder();
    const auto first = next_reading(grant, queue);
    if (!first || *first != reading_one) {
        return false;
    }
    const auto lost = record(grant, book, *first);
    if (!lost || *lost != committed_one || book.writes != 1 || queue.saved.state.used != 2) {
        return false;
    }
    Memory<delivery::Outbox> resumed{queue.saved};
    Memory<delivery::Ledger> restored{book.saved};
    const auto again = next_reading(grant, resumed);
    if (!again || *again != *first) {
        return false;
    }
    const auto ack = record(grant, restored, *again);
    if (!ack || *ack != *lost || restored.writes != 0 || !retire(grant, resumed, *ack)) {
        return false;
    }
    if (retire(grant, resumed, *ack) || resumed.writes != 1) {
        return false;
    }
    const auto second = next_reading(grant, resumed);
    if (!second) {
        return false;
    }
    const auto last = record(grant, restored, *second);
    return last && retire(grant, resumed, *last) && resumed.saved.state.used == 0 &&
           restored.saved.state.last == 2 && restored.saved.state.sum == 1 && restored.writes == 1;
}

[[nodiscard]] inline bool refusals() {
    auto queue = writer();
    auto book = recorder();
    auto different = grant;
    different.pair.epoch++;
    const Enrollment revoked{owners, std::nullopt};
    auto damaged = committed_one;
    damaged.back() ^= 1;
    const auto bad = retire(grant, queue, damaged);
    const auto old = retire(different, queue, committed_one);
    const auto denied = record(revoked, book, reading_one);
    return !bad && bad.error() == Error::unauthenticated &&
           !old && old.error() == Error::enrollment &&
           !denied && denied.error() == Error::enrollment &&
           queue.writes == 0 && book.writes == 0;
}
}  // namespace exercise
