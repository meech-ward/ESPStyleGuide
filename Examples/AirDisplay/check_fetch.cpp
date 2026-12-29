#include "main/reuse.hpp"
#include <cassert>

namespace {
using namespace air;

void blocks() {
    ReuseTrial trial;
    Client client{&trial, ReuseTrial::on_event};
    Snapshot snapshot;
    for (unsigned n = 1; n <= 96; ++n) {
        const auto row = trial.poll(&client, n, snapshot, n * 1000);
        const auto pos = (n - 1) % 48 + 1;
        const bool reuse = pos >= 13 && pos <= 36;
        assert(row.reuse == reuse && row.n == n);
        assert(row.carried == (reuse && pos != 13 && pos != 25));
        assert(row.kept == (reuse && pos != 24 && pos != 36));
        assert(row.connects == unsigned(!row.carried));
        assert(row.status == State::waiting && row.timing.status == 200);
        assert(row.timing.open_us == 11 && row.timing.headers_us == 23 && row.timing.body_us == 7);
        assert(finish_fetch(&client, row.kept) == ESP_OK);
        assert(client.calls == n && client.clears == n);
    }
    assert(client.closes == 52);
}

void faults() {
    ReuseTrial trial;
    Client client{&trial, ReuseTrial::on_event};
    Snapshot snapshot;
    unsigned n = 12;
    auto next = [&](State expected, bool keep) {
        ++n;
        const auto row = trial.poll(&client, n, snapshot, n * 1000);
        assert(row.status == expected && row.kept == keep);
        assert(finish_fetch(&client, row.kept) == ESP_OK);
        assert(client.calls == n - 12 && client.clears == client.calls);
        return row;
    };
    client.body = "SAMPLE boot=0123456789abcdef seq=1 ppm=612 temp_mc=0 rh_milli=0 age_ms=100 error=0";
    assert(next(State::live, true).connects == 1);
    client.fail_open = true;
    const auto dead = next(State::offline, false);
    assert(dead.carried && !dead.connects && !dead.timing.headers_us && !dead.timing.body_us);
    assert(snapshot.sample && snapshot.age(14'000) == 1100);
    client.fail_open = false;
    assert(next(State::live, true).connects == 1);
    client.fail_headers = true;
    const auto timeout = next(State::offline, false);
    assert(timeout.carried && !timeout.timing.status && !timeout.timing.body_us);
    client.fail_headers = false;
    client.status = 503;
    const auto busy = next(State::offline, false);
    assert(busy.timing.status == 503 && !busy.timing.body_us);
    client.status = 200;
    client.short_body = true;
    next(State::invalid, false);
    client.short_body = false;
    client.complete = false;
    next(State::invalid, false);
    client.complete = true;
    client.persistent = false;
    next(State::live, false);
    client.persistent = true;
    client.body = "SAMPLE boot=0123456789abcdef seq=1 ppm=613 temp_mc=0 rh_milli=0 age_ms=100 error=0";
    next(State::invalid, false);
    assert(snapshot.sample && snapshot.sample->ppm == 612);
    client.body = "bad";
    next(State::invalid, false);
    client.body = "EMPTY error=263";
    assert(next(State::sensor, true).connects == 1);
}
}  // namespace

int main() {
    blocks();
    faults();
}
