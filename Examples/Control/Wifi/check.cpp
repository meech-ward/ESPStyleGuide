#include "main/commands.hpp"
#include "main/history.hpp"
#include "main/transport.hpp"

#include <cassert>
#include <cstdio>
#include <thread>

namespace {

void check_send() {
    constexpr std::string_view reply{"APPLIED seq=12"};
    std::size_t offset{};
    const auto write = [&](const char* data, std::size_t remaining, bool retry) {
        assert(data == reply.data() + offset && remaining == reply.size() - offset);
        assert(retry == (offset != 0));
        const int count = remaining > 3 ? 3 : static_cast<int>(remaining);
        offset += count;
        return count;
    };
    assert(control::send_complete(reply.data(), reply.size(), write) == static_cast<int>(reply.size()));
    assert(offset == reply.size());
    for (int stopped : {0, -1}) {
        int calls{};
        const auto partial = [&](const char*, std::size_t, bool retry) {
            ++calls;
            return retry ? stopped : 1;
        };
        assert(control::send_complete(reply.data(), 2, partial) == -1);
        assert(calls == 2);
    }
    assert(control::send_complete(nullptr, 0, write) == 0);
}

void check_disconnect() {
    control::CommandGate gate;
    bool on{};
    const auto first = gate.generation();
    const auto check_locked = [&] {
        std::thread observer{[&] {
            const std::unique_lock lock{gate.mutex, std::try_to_lock};
            assert(!lock.owns_lock());
        }};
        observer.join();
    };
    assert(gate.commit(first, [&] { check_locked(); on = true; }));
    assert(on && gate.generation() == first);
    // A command passed the preliminary check. The event loop now runs
    // before the command can commit. It must release any earlier output.
    gate.disconnected([&] { check_locked(); on = false; });
    assert(!on && !gate.commit(first, [&] { on = true; }));
    assert(!on);
    const auto next = gate.generation();
    assert(next != first && gate.commit(next, [&] { on = true; }));
    assert(on);
}

}  // namespace

int main() {
    check_send();
    check_disconnect();
    using namespace std::string_view_literals;
    using control::parse_request;
    const auto command = parse_request("4294967295 -100");
    assert(command && command->sequence == UINT32_MAX && command->percent == -100);
    for (const auto bad : {"1"sv, "1 2 3"sv, "-1 0"sv, "1 1\0"sv, "a 42"sv,
                           "1  100"sv, "4294967296 1"sv, " 1"sv, "1 2147483648"sv}) {
        assert(!parse_request(bad));
    }

    history::History<6> recorder;
    assert(!recorder.latest().item && !recorder.front() && !recorder.acknowledge(0));
    assert(!recorder.begin(0) && !recorder.begin(10001));
    assert(recorder.begin(10) && !recorder.begin(2));
    for (unsigned i = 1; i <= 8; ++i) {
        recorder.offer({100 * i, 500, 25'000, 42'000});
    }
    assert(recorder.front()->sequence == 1 && recorder.latest().item->sequence == 8);
    assert(!recorder.acknowledge(2) && recorder.acknowledge(1));
    assert(!recorder.acknowledge(1) && recorder.acknowledge(2));
    recorder.offer({900, 500, 25'000, 42'000});
    recorder.offer({1000, 500, 25'000, 42'000});
    recorder.finish(0);
    const auto p = recorder.progress();
    assert(p.first == 1 && p.offered == 10 && p.pending == 6 && p.dropped == 2);
    assert(!p.running && !p.error && !recorder.begin(2));
    for (const auto sequence : {3u, 4u, 5u, 6u, 9u, 10u}) {
        assert(recorder.front()->sequence == sequence && recorder.acknowledge(sequence));
    }
    assert(!recorder.front() && recorder.begin(2));
    recorder.finish(123);
    assert(recorder.progress().first == 11 && recorder.progress().error == 123);
    assert(recorder.latest().item->sequence == 10 && recorder.progress().offered == 0);
    assert(recorder.latest().error == 123 && recorder.begin(2));
    assert(!recorder.progress().error && recorder.latest().error == 123);
    recorder.finish(264);
    assert(recorder.begin(1) && recorder.latest().error == 264);
    assert(recorder.latest().item->reading.time_ms == 1000);
    recorder.offer({5000, 510, 25'000, 42'000});
    assert(!recorder.latest().error && recorder.latest().item->sequence == 11);
    recorder.finish(263);  // Cleanup failed after a successful conversion.
    assert(recorder.latest().error == 263 && !recorder.begin(1));
    assert(recorder.acknowledge(11) && recorder.begin(1));
    assert(recorder.latest().error == 263);
    history::History<16> burst;
    assert(burst.begin(18));
    for (unsigned i = 1; i <= 18; ++i) {
        burst.offer({100 * i, 500, 25'000, 42'000});
    }
    burst.finish(0);
    assert(burst.progress().pending == 16 && burst.progress().dropped == 2);
    for (unsigned i = 1; i <= 16; ++i) {
        assert(burst.front()->sequence == i && burst.acknowledge(i));
    }
    assert(!burst.front() && burst.latest().item->sequence == 18);
    std::puts("Control Wi-Fi host passed. Short writes, disconnect, parsing, overflow, stale ACKs, wrap, retained latest.");
}
