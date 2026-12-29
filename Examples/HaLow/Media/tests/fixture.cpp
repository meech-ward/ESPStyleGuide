#include "../capture.hpp"
#include "../stream.hpp"

#include <array>
#include <cerrno>
#include <cstdio>
#include <cstdlib>
#include <string_view>

namespace {
constexpr std::uint32_t id = 0x01020304;
constexpr auto local = "127.0.0.1";
std::string_view mode;
unsigned borrowed{}, released{}, audio{}, video{};
}  // namespace

namespace capture {
std::span<const std::uint8_t> frame() {
    if (mode == "missing") {
        return {};
    }
    if (borrowed != released) {
        std::abort();
    }
    ++borrowed;
    // Transport validates only the envelope. The offline clip test decodes actual JPEGs.
    static std::array<std::uint8_t, 16385> picture{0xff, 0xd8, 0x42, 0xff, 0xd9};
    if (mode == "oversize") {
        return picture;
    }
    return std::span{picture}.first(mode == "broken" ? 4 : 5);
}

void release() {
    ++released;
}
}  // namespace capture

void stream::observe(std::uint32_t run, bool picture, std::uint32_t seq,
                     std::span<const std::uint8_t> payload) {
    auto& count = picture ? video : audio;
    if (run != id || seq != count || (picture ? payload.size() < 4 : payload.size() != 640)) {
        std::abort();
    }
    ++count;
}

int main(int argc, char** argv) {
    if (argc != 5) {
        return 1;
    }
    mode = argv[1];
    const auto port = static_cast<std::uint16_t>(std::atoi(argv[2]));
    const auto timeout = static_cast<unsigned>(std::atoi(argv[3]));
    const auto fps = static_cast<unsigned>(std::atoi(argv[4]));
    if (mode == "receive") {
        const auto trial = stream::receive(local, timeout, port);
        std::printf("OBSERVED audio=%u video=%u\n", audio, video);
        if (trial.bytes && !audio) {
            return 1;
        }
    } else {
        const auto policy = mode.size() == 1 ? static_cast<stream::Writes>(mode.front())
                                             : stream::Writes::split;
        const auto trial = stream::send(local, id, fps, timeout, port, policy);
        if (trial.run != id || borrowed != released) {
            return 1;
        }
        std::printf("RELEASED video=%u\n", released);
    }
}
