#include "../main/receiver.hpp"

#include <cstdio>
#include <string_view>

int main() {
    using namespace std::literals;
    using gnss::Receiver;
    using gnss::State;

    // Synthetic no-fix sentence, with neither a time nor coordinates.
    constexpr auto sentence = "$GNGGA,,,,,,0,00,99.99,,,,,,*56\r\n"sv;
    constexpr auto arrived_ms = 1'000;
    constexpr auto drained_ms = 5'000;
    Receiver on_time{0};
    on_time.feed(sentence, arrived_ms);
    if (on_time.state(arrived_ms) != State::no_fix || on_time.state(drained_ms) != State::timeout) {
        return 1;
    }

    // If the same bytes sit in the ring until the owner resumes, the parser
    // has no way to recover their true age from the read completion time.
    Receiver late{0};
    late.feed(sentence, drained_ms);
    if (late.state(drained_ms) != State::no_fix) {
        return 1;
    }

    // After a flush even a sentence crossing the boundary needs a new start.
    for (std::size_t split = 1; split < sentence.size(); ++split) {
        Receiver recovered{0};
        recovered.feed(sentence.substr(0, split), 0);
        recovered = Receiver{drained_ms};
        recovered.feed(sentence.substr(split), drained_ms + 1);
        if (recovered.state(drained_ms + 1) != State::waiting || recovered.counts().reports) {
            return 1;
        }
        recovered.feed(sentence, drained_ms + 200);
        if (recovered.state(drained_ms + 200) != State::no_fix || recovered.counts().reports != 1) {
            return 1;
        }
    }
    std::puts("GNSS host check exposed stale read timing and verified recovery at every split");
}
