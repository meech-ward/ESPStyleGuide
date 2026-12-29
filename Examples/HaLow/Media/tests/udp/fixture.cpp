#include "../../capture.hpp"
#include "../../udp.hpp"

#include <array>
#include <cstdio>
#include <cstdlib>
#include <string_view>

namespace {
unsigned borrowed{}, released{};
}  // namespace

namespace capture {

std::span<const std::uint8_t> frame() {
    if (borrowed != released) {
        std::abort();
    }
    ++borrowed;
    static std::array<std::uint8_t, 5371> bytes{0xff, 0xd8};
    bytes[2] = borrowed;
    bytes[5369] = 0xff;
    bytes[5370] = 0xd9;
    return bytes;
}

void release() {
    ++released;
}
}  // namespace capture

int main(int argc, char** argv) {
    constexpr auto host = "127.0.0.1";
    if (argc == 2) {
        const auto pacing = std::string_view{argv[1]} == "spread" ? datagram::Pacing::spread
                                                                  : datagram::Pacing::consecutive;
        const auto result = datagram::send(host, 42, pacing);
        return result.error || result.run != 42 || !borrowed || borrowed != released;
    }
    std::puts("listening");
    std::fflush(stdout);
    return datagram::receive(host, 42).error != 0;
}
