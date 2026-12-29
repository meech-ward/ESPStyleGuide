#include "partition.hpp"
#include "preload.hpp"

#include <cstdio>
#include <string_view>

int main(int argc, char** argv) {
    snapshot::image.fill(0xff);
    if (!preload::fill("FILL 00001234abcdef00 3969", [] {})) {
        return 1;
    }
    if (argc == 2 && std::string_view{argv[1]} == "wrap") {
        // Keep one old head. Write a new boot through the last sector and back to sector zero.
        offline::FlashRing ring;
        if (!ring.open()) {
            return 1;
        }
        for (unsigned i = 1; i < 3969; ++i) {
            if (!ring.acknowledge({0x1234abcdef00, i})) {
                return 1;
            }
        }
        for (unsigned i = 1; i <= 64; ++i) {
            const offline::Sample row{.boot = UINT64_MAX, .time_ms = 7'000ULL * i, .destination = 7,
                                      .sequence = i, .temp_mc = -9000, .rh_milli = 0, .ppm = 450};
            if (!ring.append(row)) {
                return 1;
            }
        }
    }
    const auto& bytes = snapshot::image;
    return std::fwrite(bytes.data(), 1, bytes.size(), stdout) == bytes.size() && !std::fflush(stdout) ? 0 : 1;
}
