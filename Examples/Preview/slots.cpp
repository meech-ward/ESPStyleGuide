// Exercise the synchronous buffer owner used by the WebSocket server.
#include "main/viewers.hpp"

#include <cstdio>
#include <utility>

namespace {
void check(bool passed, int line) {
    if (!passed) {
        std::fprintf(stderr, "Viewer check failed at slots.cpp line %d\n", line);
        std::exit(EXIT_FAILURE);
    }
}
#define CHECK(test) check((test), __LINE__)
}  // namespace

int main() {
    using preview::Refusal;
    constexpr auto bytes = 65536u + 8;
    preview::Viewers viewers{bytes};
    unsigned attempts{};
    bool fail_next{};
    const auto allocate = [&](std::size_t size) -> std::uint8_t* {
        ++attempts;
        if (std::exchange(fail_next, false)) return nullptr;
        return static_cast<std::uint8_t*>(std::malloc(size));
    };

    CHECK(viewers.active() == 0);
    const auto first = viewers.acquire(10, allocate);
    CHECK(first && first->size() == bytes);
    first->back() = 17;

    // Another viewer can join even when we cannot allocate another buffer.
    fail_next = true;
    const auto again = viewers.acquire(10, allocate);
    CHECK(again && again->data() == first->data() && again->back() == 17);
    const auto second = viewers.acquire(11, allocate);
    CHECK(second && second->size() == bytes && second->data() == first->data());
    CHECK(viewers.acquire(12, allocate) == std::unexpected(Refusal::busy));
    viewers.release(12);
    CHECK(viewers.active() == 2 && attempts == 1 && fail_next);

    viewers.release(10);
    CHECK(viewers.acquire(12, allocate).has_value());
    viewers.release(10);  // Closing the old owner again cannot release its replacement.
    CHECK(viewers.active() == 2 && attempts == 1);
    viewers.release(11);
    viewers.release(12);
    CHECK(viewers.active() == 0);

    // The last close freed the storage. Failure must leave the lease available.
    CHECK(viewers.acquire(10, allocate) == std::unexpected(Refusal::no_memory));
    CHECK(viewers.active() == 0 && attempts == 2);
    const auto reopened = viewers.acquire(10, allocate);
    CHECK(reopened && reopened->size() == bytes && attempts == 3);
    viewers.release(10);
    CHECK(viewers.active() == 0);
    std::puts("Viewer leases passed reuse, allocation failure, full capacity and reopen.");
}
