#include "exercise.hpp"

#include <cstdio>
#include <cstdlib>
#ifdef RECEIPT_PSA
#include <psa/crypto.h>
#endif

namespace {
using namespace exercise;

void check(bool pass, int line) {
    if (!pass) {
        std::fprintf(stderr, "receipt check failed at line %d\n", line);
        std::exit(1);
    }
}
#define CHECK(x) check(static_cast<bool>(x), __LINE__)

bool failed(const auto& result, Error error) {
    return !result && result.error() == error;
}

void check_grants() {
    auto book = recorder();
    auto queue = writer();
    const auto initial = encode(queue.saved.state);
    auto other = grant;
    other.key->front() += 1;
    CHECK(failed(record(other, book, reading_one), Error::unauthenticated));
    CHECK(failed(retire(other, queue, committed_one), Error::unauthenticated));

    for (const auto pair : {Pair{12, 22, 3}, Pair{11, 23, 3}, Pair{11, 22, 4}}) {
        // Hold the key fixed to isolate the local identity and epoch checks.
        const Enrollment replacement{pair, public_key};
        CHECK(failed(record(replacement, book, reading_one), Error::enrollment));
        CHECK(failed(retire(replacement, queue, committed_one), Error::enrollment));
        CHECK(failed(next_reading(replacement, queue), Error::enrollment));
        // A valid exchange for a new owner cannot consume old state.
        auto new_queue = writer();
        auto new_book = recorder();
        new_queue.saved.pair = pair;
        new_book.saved.pair = pair;
        const auto request = next_reading(replacement, new_queue);
        CHECK(request);
        CHECK(failed(record(replacement, book, *request), Error::enrollment));
        const auto ack = record(replacement, new_book, *request);
        CHECK(ack);
        CHECK(failed(retire(replacement, queue, *ack), Error::enrollment));
        CHECK(retire(replacement, new_queue, *ack));
    }
    for (const auto& denied : {Enrollment{owners, std::nullopt}, Enrollment{owners, Key{}},
                               Enrollment{{11, 11, 3}, public_key}, Enrollment{{11, 22, 0}, public_key}}) {
        CHECK(failed(next_reading(denied, queue), Error::enrollment));
        CHECK(failed(record(denied, book, reading_one), Error::enrollment));
        CHECK(failed(retire(denied, queue, committed_one), Error::enrollment));
    }
    CHECK(encode(queue.saved.state) == initial && queue.writes == 0 && book.writes == 0);
}

void check_contract() {
    auto book = recorder();
    auto queue = writer();
    CHECK(failed(record(grant, book, committed_one), Error::frame));
    CHECK(failed(retire(grant, queue, reading_one), Error::frame));
    CHECK(failed(retire(grant, queue, std::span{committed_one}.first<59>()), Error::frame));
    CHECK(failed(record(grant, book, std::array<std::uint8_t, 61>{}), Error::frame));
    CHECK(failed(record(grant, book, delivery::pack(delivery::Kind::data, {7, 1, 1})), Error::frame));
    const auto before = encode(queue.saved.state);
    for (const auto other : {delivery::Reading{8, 1, 1}, delivery::Reading{7, 2, 0},
                             delivery::Reading{7, 1, 0}}) {
        const auto answer = wire::seal(grant, wire::Purpose::committed, other);
        CHECK(answer && failed(retire(grant, queue, *answer), Error::operation));
    }
    CHECK(encode(queue.saved.state) == before && queue.writes == 0 && book.writes == 0);
    const auto valid = record(grant, book, reading_one);
    CHECK(valid && *valid == committed_one);
    const auto conflict = wire::seal(grant, wire::Purpose::reading, {7, 1, 0});
    CHECK(conflict && failed(record(grant, book, *conflict), Error::operation));
    CHECK(book.writes == 1 && book.saved.state.sum == 1);
}

// Every eight-bit GNSS status batch, including all zeros and adjacent equal
// values. Lose each first reply and reopen both saved copies before retry.
void check_batches() {
    for (unsigned batch = 0; batch < 256; ++batch) {
        delivery::Outbox pending{.run = 1 + batch};
        for (unsigned i = 0; i < 8; ++i) {
            CHECK(offer(pending, (batch >> i) & 1u));
        }
        Memory<delivery::Outbox> queue{{owners, pending}};
        Memory<delivery::Ledger> book{{owners, {.run = pending.run}}};
        unsigned sum = 0;
        for (unsigned i = 0; i < 8; ++i) {
            const auto request = next_reading(grant, queue);
            CHECK(request);
            const auto lost = record(grant, book, *request);
            sum += (batch >> i) & 1u;
            CHECK(lost && book.saved.state.last == i + 1 && book.saved.state.sum == sum);
            CHECK(book.saved.state.value == ((batch >> i) & 1u));
            CHECK(queue.saved.state.used == 8 - i && book.writes == 1);
            queue = Memory<delivery::Outbox>{queue.saved};
            book = Memory<delivery::Ledger>{book.saved};
            const auto retry = next_reading(grant, queue);
            CHECK(retry && *retry == *request);
            const auto ack = record(grant, book, *retry);
            CHECK(ack && *ack == *lost && book.writes == 0);
            CHECK(retire(grant, queue, *ack));
            CHECK(failed(retire(grant, queue, *ack), Error::operation));
            CHECK(queue.writes == 1 && queue.saved.state.used == 7 - i);
        }
        CHECK(!front(queue.saved.state) && book.saved.state.sum == sum);
    }
}

// Simulate the two possible outcomes of one failed save. Re-open only after
// the fixture supplies a known record, including the original binding.
void check_uncertainty(Write failure) {
    auto book = recorder();
    book.next = failure;
    CHECK(failed(record(grant, book, reading_one), Error::storage));
    CHECK(!book.load() && failed(record(grant, book, reading_one), Error::storage));
    CHECK(book.writes == 1 && book.saved.state.last == (failure == Write::fail_after ? 1u : 0u));
    Memory<delivery::Ledger> known{book.saved};
    const auto ack = record(grant, known, reading_one);
    CHECK(ack && *ack == committed_one && known.saved.state.sum == 1);
    CHECK(known.writes == (failure == Write::fail_after ? 0u : 1u));

    auto queue = writer();
    queue.next = failure;
    CHECK(failed(retire(grant, queue, *ack), Error::storage));
    CHECK(!queue.load() && failed(retire(grant, queue, *ack), Error::storage));
    CHECK(failed(next_reading(grant, queue), Error::storage));
    CHECK(queue.writes == 1 && queue.saved.state.used == (failure == Write::fail_after ? 1u : 2u));
    Memory<delivery::Outbox> restored{queue.saved};
    if (failure == Write::fail_before) {
        CHECK(retire(grant, restored, *ack));
    }
    CHECK(failed(retire(grant, restored, *ack), Error::operation));
    CHECK(restored.saved.state.used == 1 && restored.saved.state.first == 2);
}
}  // namespace

int main() {
#ifdef RECEIPT_PSA
    CHECK(psa_crypto_init() == PSA_SUCCESS);
#endif
    CHECK(exercise::round_trip());
    CHECK(exercise::refusals());
    check_grants();
    check_contract();
    check_batches();
    check_uncertainty(Write::fail_before);
    check_uncertainty(Write::fail_after);
    std::puts("Receipt passed. Two wire images, 256 batches, 2048 lost replies, owner change and uncertain saves.");
}
