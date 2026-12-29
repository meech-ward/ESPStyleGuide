// Include the firmware once to reach the private Block through its public send().
#include "fake.hpp"
#include "../main/main.cpp"

void telemetry::sync_clock() {}

namespace {
using fake::run;
const Route route{bench_wifi_source(), 2};

void fault(Fault injected, Result expected, unsigned writes = 2, unsigned reads = 2) {
    run = {injected};
    Block block{route};
    assert(block.send(fake::boot, 1, true));
    assert(block.retained() && block.connections() == 1 && run.clears == 1);

    // Always start the fault on a retained connection. A rejected path or
    // route must not send a second body. A late route change cancels the ACK.
    assert(block.send(fake::boot, 2, injected != Fault::cleanup) == expected);
    assert(!block.retained() && !block.connections() && !fake::http.live);
    assert(run.created == 1 && run.cleaned == 1 && run.writes == writes && run.reads == reads);
    assert(run.clears == 1u + (injected == Fault::clear));
    if (expected) {
        assert(block.send(fake::boot, 3, false));
        assert(!block.retained() && block.connections() == 1 && run.created == 2 && run.cleaned == 2);
    } else if (expected.error() == Failure::retired) {
        assert(block.send(fake::boot, 3, true) == expected && run.created == 1);
    }
}

void failures() {
    fault(Fault::path, std::unexpected(Failure::setup), 1, 1);
    fault(Fault::certificate, std::unexpected(Failure::certificate), 1, 1);
    fault(Fault::retire_open, std::unexpected(Failure::retired), 1, 1);
    fault(Fault::retire_reply, std::unexpected(Failure::retired));
    fault(Fault::short_write, std::unexpected(Failure::transport), 2, 1);
    fault(Fault::lost, std::unexpected(Failure::transport), 2, 1);
    for (auto issue : {Fault::conflict, Fault::busy, Fault::server_error, Fault::redirect}) {
        fault(issue, std::unexpected(Failure::refused), 2, 1);
    }
    for (auto issue : {Fault::length, Fault::chunked}) {
        fault(issue, std::unexpected(Failure::bad_reply), 2, 1);
    }
    for (auto issue : {Fault::wrong_seq, Fault::wrong_boot}) {
        fault(issue, std::unexpected(Failure::bad_reply));
    }
    for (auto issue : {Fault::short_read, Fault::incomplete}) {
        fault(issue, std::unexpected(Failure::transport));
    }
    // Valid receipt, but the handle cannot be used again.
    for (auto issue : {Fault::peer_close, Fault::clear, Fault::cleanup}) {
        fault(issue, {});
    }

    // The burst caller must stop on a terminal error, even in a reuse block.
    for (auto issue : {Fault::busy, Fault::conflict, Fault::redirect, Fault::server_error, Fault::wrong_seq,
                       Fault::wrong_boot, Fault::length, Fault::chunked, Fault::retire_reply,
                       Fault::path, Fault::certificate}) {
        run = {issue, 15};
        assert(!exercise(route, fake::boot));
        assert(!run.delays && !fake::http.live && run.created == run.cleaned);
        assert(run.writes == ((issue == Fault::path || issue == Fault::certificate) ? 14u : 15u));
    }
    run = {Fault::lost, 15, 2};
    assert(!exercise(route, fake::boot));
    assert(run.writes == 16 && run.delays == 1 && run.created == 14 && run.cleaned == 14);
}
}  // namespace

int main(int argc, char** argv) {
    assert(argc == 2);
    const std::string_view mode{argv[1]};
    if (mode == "faults") {
        failures();
        return 0;
    }
    const unsigned lost = mode == "lost";
    assert(lost || mode == "normal");
    run = {lost ? Fault::lost : Fault::none, 15};
    app_main();
    assert(run.created == 104 + lost && run.cleaned == run.created && !fake::http.live);
    assert(run.writes == 192 + lost && run.reads == 192 && run.clears == 88 && run.delays == lost);
}
