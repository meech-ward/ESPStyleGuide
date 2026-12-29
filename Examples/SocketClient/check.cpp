#include "components/outbound/assembly.hpp"
#include "main/protocol.hpp"

#include <cassert>
#include <cstdio>
#include <string>

using namespace std::chrono_literals;
using namespace std::string_view_literals;

int main() {
    outbound::Backoff retry;
    for (const auto delay : {250u, 500u, 1000u, 2000u, 4000u, 4000u}) {
        assert(retry.take() == delay);
    }
    retry.exchanged();
    assert(retry.take() == 250);

    const std::string full(outbound::capacity, 'X');
    for (std::size_t split = 0; split <= full.size(); ++split) {
        outbound::Assembly parts;
        auto first = parts.append(false, false, full.substr(0, split), 10ms, 20ms);
        assert(first && !*first);
        assert(!parts.expired(2009ms));
        auto last = parts.append(true, true, full.substr(split), 160ms, 2009ms);
        assert(last && *last && (**last).text == full && (**last).received == 10ms);
        assert(!parts.expired(9999ms));
        auto next = parts.append(false, true, "ok", 9999ms, 9999ms);
        assert(next && *next && (**next).text == "ok" && (**next).received == 9999ms);
    }
    outbound::Assembly late;
    assert(late.append(false, false, "SAY ", 250ms, 260ms));
    assert(late.expired(2250ms));
    auto expired = late.append(true, true, "1 1 a", 2249ms, 2250ms);
    assert(!expired && expired.error() == "incomplete"sv);
    assert(!outbound::Assembly{}.append(false, true, "A", 0ms, 2000ms));
    assert(!outbound::Assembly{}.append(true, true, "partial", 0ms, 0ms));
    assert(!outbound::Assembly{}.append(false, true, full + "X", 0ms, 0ms));
    outbound::Assembly invalid;
    assert(invalid.append(false, false, full, 0ms, 0ms));
    assert(!invalid.append(true, true, "X", 0ms, 0ms));
    outbound::Assembly restarted;
    assert(restarted.append(false, false, "a", 0ms, 0ms));
    assert(!restarted.append(false, true, "b", 1ms, 1ms));
    for (auto bad : {""sv, "\r"sv, "abc\0xyz"sv, "\x7f"sv, "\xff"sv}) {
        assert(!outbound::Assembly{}.append(false, true, bad, 0ms, 0ms));
    }

    say::Conversation app;
    std::array<char, outbound::capacity> reply{};
    auto ask = [&](std::string_view text) {
        return std::string_view{reply.data(), app.reply(text, reply)};
    };
    app.begin(7);
    for (auto bad : {"", "OTHER 1 1 ok", "SAY 7 1 ", "SAY +7 1 ok", "SAY 7 1x x",
                     "SAY 7 -1 x", "SAY 7 4294967296 x", "SAY 7 1"}) {
        assert(ask(bad) == "INVALID");
    }
    assert(ask("SAY 7 0 zero") == "ORDER");
    assert(ask("SAY 7 1 hello") == "OK 1 hello");
    assert(ask("SAY 7 1 duplicate") == "ORDER");
    assert(ask("SAY 7 4294967295 last") == "OK 4294967295 last");
    app.begin(8);
    assert(ask("SAY 7 1 late") == "STALE");
    assert(app.reply("SAY 8 1 small", std::span{reply}.first(3)) == 0);
    const std::string body(120, 'a');
    assert(ask("SAY 8 1 " + body) == "OK 1 " + body);
    std::puts("SocketClient message checks passed. All 129 split positions, boundaries, backoff and sessions.");
}
