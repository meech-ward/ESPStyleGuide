#pragma once

#include <delivery.hpp>

#include <algorithm>
#include <array>
#include <cstdint>
#include <expected>
#include <optional>
#include <span>

namespace receipt {

using Key = std::array<std::uint8_t, 32>;
using Tag = std::array<std::uint8_t, 32>;
using Body = std::array<std::uint8_t, 28>;
using Frame = std::array<std::uint8_t, Body{}.size() + Tag{}.size()>;

enum class Error { enrollment, frame, crypto, unauthenticated, operation, storage };
template<class T>
using Result = std::expected<T, Error>;

// The host and the board use different library adapters for these two calls.
[[nodiscard]] Result<Tag> sign(const Key&, const Body&);
[[nodiscard]] Result<bool> verify(const Key&, const Body&, const Tag&);

struct Pair {
    std::uint32_t writer;
    std::uint32_t recorder;
    std::uint32_t epoch;
    bool operator==(const Pair&) const = default;
};

struct Enrollment {
    Pair pair;
    std::optional<Key> key;  // No grant when absent.
};

template<class T>
struct Record {
    Pair pair;  // Keep the original owner with its state, including through replacement.
    T state;
};

namespace wire {
enum class Purpose : std::uint8_t { reading = 1, committed = 2 };

[[nodiscard]] inline bool active(const Enrollment& local) {
    const auto [writer, recorder, epoch] = local.pair;
    return writer && recorder && writer != recorder && epoch && local.key && *local.key != Key{};
}

inline void put(Body& body, unsigned offset, std::uint32_t n) {
    for (unsigned i = 0; i < 4; ++i) {
        body[offset + i] = static_cast<std::uint8_t>(n >> (24 - 8 * i));
    }
}

[[nodiscard]] inline std::uint32_t get(const Body& body, unsigned offset) {
    std::uint32_t value = 0;
    for (unsigned i = 0; i < 4; ++i) {
        value = (value << 8) | body[offset + i];
    }
    return value;
}

[[nodiscard]] inline Result<Frame> seal(const Enrollment& local, Purpose purpose, delivery::Reading r) {
    if (!active(local)) {
        return std::unexpected(Error::enrollment);
    }
    Body body{'R', 'C', 1, static_cast<std::uint8_t>(purpose)};
    put(body, 4, local.pair.writer);
    put(body, 8, local.pair.recorder);
    put(body, 12, local.pair.epoch);
    put(body, 16, r.run);
    put(body, 20, r.id);
    put(body, 24, r.value);
    const auto tag = sign(*local.key, body);
    if (!tag) {
        return std::unexpected(tag.error());
    }
    Frame frame{};
    std::copy(body.begin(), body.end(), frame.begin());
    std::copy(tag->begin(), tag->end(), frame.begin() + body.size());
    return frame;
}

[[nodiscard]] inline Result<delivery::Reading> open(const Enrollment& local, Purpose expected,
                                                  std::span<const std::uint8_t> bytes) {
    if (!active(local)) {
        return std::unexpected(Error::enrollment);
    }
    if (bytes.size() != Frame{}.size()) {
        return std::unexpected(Error::frame);
    }
    Body body{};
    Tag tag{};
    std::copy_n(bytes.begin(), body.size(), body.begin());
    std::copy_n(bytes.begin() + body.size(), tag.size(), tag.begin());
    const auto checked = verify(*local.key, body, tag);
    if (!checked) {
        return std::unexpected(checked.error());
    }
    if (!*checked) {
        return std::unexpected(Error::unauthenticated);
    }
    if (body[0] != 'R' || body[1] != 'C' || body[2] != 1 ||
        body[3] != static_cast<std::uint8_t>(expected)) {
        return std::unexpected(Error::frame);
    }
    if (Pair{get(body, 4), get(body, 8), get(body, 12)} != local.pair) {
        return std::unexpected(Error::enrollment);
    }
    return delivery::Reading{get(body, 16), get(body, 20), get(body, 24)};
}
}  // namespace wire

// One serialized caller per end. load() returns an optional copy of the
// last confirmed record. An uncertain commit must block subsequent loads.
[[nodiscard]] inline Result<Frame> next_reading(const Enrollment& writer, const auto& outbox) {
    const auto saved = outbox.load();
    if (!saved) {
        return std::unexpected(Error::storage);
    }
    if (saved->pair != writer.pair) {
        return std::unexpected(Error::enrollment);
    }
    const auto reading = delivery::front(saved->state);
    if (!reading) {
        return std::unexpected(Error::operation);
    }
    return wire::seal(writer, wire::Purpose::reading, *reading);
}

[[nodiscard]] inline Result<Frame> record(const Enrollment& recorder, auto& ledger,
                                          std::span<const std::uint8_t> bytes) {
    const auto reading = wire::open(recorder, wire::Purpose::reading, bytes);
    if (!reading) {
        return std::unexpected(reading.error());
    }
    auto candidate = ledger.load();
    if (!candidate) {
        return std::unexpected(Error::storage);
    }
    if (candidate->pair != recorder.pair) {
        return std::unexpected(Error::enrollment);
    }
    switch (delivery::accept(candidate->state, *reading)) {
    case delivery::Action::reject:
        return std::unexpected(Error::operation);
    case delivery::Action::applied:
        if (!ledger.commit(*candidate)) {
            return std::unexpected(Error::storage);
        }
        break;
    case delivery::Action::duplicate:
        break;  // Already in the confirmed record. Reply without another write.
    }
    return wire::seal(recorder, wire::Purpose::committed, *reading);
}

[[nodiscard]] inline Result<void> retire(const Enrollment& writer, auto& outbox,
                                         std::span<const std::uint8_t> bytes) {
    const auto ack = wire::open(writer, wire::Purpose::committed, bytes);
    if (!ack) {
        return std::unexpected(ack.error());
    }
    auto candidate = outbox.load();
    if (!candidate) {
        return std::unexpected(Error::storage);
    }
    if (candidate->pair != writer.pair) {
        return std::unexpected(Error::enrollment);
    }
    if (!delivery::confirm(candidate->state, *ack)) {
        return std::unexpected(Error::operation);
    }
    if (!outbox.commit(*candidate)) {
        return std::unexpected(Error::storage);
    }
    return {};
}
}  // namespace receipt
