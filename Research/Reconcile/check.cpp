// Simulate an in-flight write. The state lock must remain available throughout.
#include "settings.hpp"
#include "wire.hpp"

#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <semaphore>
#include <thread>

namespace {
using namespace std::chrono_literals;

void check(bool ok, int line) {
    if (!ok) {
        std::fprintf(stderr, "Failed at check.cpp line %d\n", line);
        std::abort();
    }
}
#define CHECK(test) check((test), __LINE__)

struct Store {
    settings::Save result{};
    bool block{};
    unsigned calls{};
    std::binary_semaphore started{0};
    std::binary_semaphore resume{0};

    settings::Save write(std::uint16_t) {
        ++calls;
        if (block) {
            started.release();
            CHECK(resume.try_acquire_for(3s));
        }
        return result;
    }
};

void test(bool success, bool fault) {
    Store store;
    settings::Monitor monitor{store, room::Setting{1200, room::Origin::saved}};
    monitor.record(1300, 1);
    store.block = true;
    if (!success) store.result = std::unexpected(settings::SaveError{0x6001, true});
    std::thread writer{[&] {
        const auto result = monitor.change(900);
        CHECK(result.outcome == (success ? room::Outcome::saved : room::Outcome::uncertain));
    }};
    CHECK(store.started.try_acquire_for(3s));
    monitor.record(1300, 2);
    const auto before = monitor.snapshot();
    CHECK(before.threshold->ppm == 1200 && before.reading->sequence == 2);
    CHECK(!before.persistence_uncertain && room::warning(before) == room::Warning::raised);
    if (fault) monitor.fail(1, 3);
    store.resume.release();
    writer.join();

    auto current = monitor.snapshot();
    CHECK(current.reading->sequence == 2 && current.reading->at == 2);
    CHECK(current.threshold->ppm == (success ? 900 : 1200));
    CHECK(current.persistence_uncertain == !success);
    CHECK(current.streak == (success || fault ? 0 : 2));
    CHECK(current.fault.has_value() == fault);
    if (fault) CHECK(room::warning(current) == room::Warning::unavailable);

    store.block = false;
    CHECK(monitor.change(399).outcome == room::Outcome::rejected);
    CHECK(store.calls == 1);
    store.result = std::unexpected(settings::SaveError{0x110b, false});
    CHECK(monitor.change(1100).outcome == room::Outcome::not_saved);
    current = monitor.snapshot();
    CHECK(current.persistence_uncertain == !success);
    CHECK(wire::encode(current.threshold, current.change, current.persistence_uncertain)[14] == !success);
    CHECK(current.streak == (success || fault ? 0 : 2));
    store.result = {};
    CHECK(monitor.change(1200).outcome == room::Outcome::saved);
    CHECK(!monitor.snapshot().persistence_uncertain && store.calls == 3);
    CHECK(monitor.snapshot().streak == (success || fault ? 0 : 2));
}
}  // namespace

int main() {
    for (bool success : {true, false}) {
        for (bool fault : {true, false}) test(success, fault);
    }
    std::puts("Four in-flight save cases preserved readings and faults.");
}
