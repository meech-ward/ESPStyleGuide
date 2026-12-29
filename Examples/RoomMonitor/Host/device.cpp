// Private line protocol between the simulator and its C++ child. No hardware
// or network dependencies. Only GET and SET are exposed to the browser.
#include "protocol.hpp"

#include <iostream>
#include <string>

namespace {
struct Memory final : room::Store {
    std::optional<std::uint16_t> value;
    bool lose_confirmation{};

    room::Lookup restore() override { return value; }

    room::Save write(std::uint16_t ppm) override {
        value = ppm;
        if (lose_confirmation) {
            lose_confirmation = false;
            return std::unexpected(room::SaveFailure{85, true});
        }
        return {};
    }
};
}  // namespace

int main() {
    Memory memory;
    std::uint64_t boot{0xface000000000001ull};
    std::optional<room::Service> device{std::in_place, boot, memory};
    room::Metrics m{};
    std::uint64_t now{};
    while (std::cin >> now >> m.queued >> m.sent >> m.dropped >> m.failed >> m.retries) {
        if (std::cin.get() != ' ') return 1;
        std::string line;
        if (!std::getline(std::cin, line)) return 1;
        auto result = room::Outcome::none;
        if (line.starts_with("SAMPLE ")) {
            unsigned ppm{}, humidity{};
            int temperature{};
            if (std::sscanf(line.c_str(), "SAMPLE %u %d %u", &ppm, &temperature, &humidity) != 3 ||
                ppm > 65535 || temperature < -45000 || temperature > 130000 || humidity > 100000) return 1;
            (void)device->record(now, static_cast<std::uint16_t>(ppm), temperature, humidity);
        } else if (line == "FAULT") {
            device->fault(264);
        } else if (line == "LOSE") {
            memory.lose_confirmation = true;
        } else if (line == "REBOOT") {
            memory.lose_confirmation = false;
            device.emplace(++boot, memory);
        } else if (line != "DISPLAY") {
            result = room::command(*device, line);
        }
        char bytes[640];
        const auto state = device->snapshot();
        const auto body = line == "DISPLAY" ? room::display(bytes, state, now)
                                            : room::json(bytes, state, now, result, m);
        if (!body) return 1;
        std::cout << *body << std::endl;
    }
    return std::cin.eof() ? 0 : 1;
}
