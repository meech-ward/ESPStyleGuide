#pragma once

#ifdef ESP_PLATFORM
#include <esp_rom_crc.h>
#else
#include <zlib.h>
#endif

#include <array>
#include <cstdint>
#include <span>

namespace media_signal {

using Word = std::uint32_t;
using Payload = std::span<const std::uint8_t>;

inline Word update(Word crc, Payload bytes) {
#ifdef ESP_PLATFORM
    return esp_rom_crc32_le(crc, bytes.data(), bytes.size());
#else
    // zlib treats a null pointer as a request to start a new CRC. An
    // empty datagram payload must leave its header checksum intact.
    if (bytes.empty()) {
        return crc;
    }
    return crc32(crc, bytes.data(), static_cast<unsigned>(bytes.size()));
#endif
}

// 16 kHz mono PCM16LE. Switch between 500 and 1000 Hz each second.
// Both periods fit exactly into each 320-sample block.
constexpr auto tone(unsigned seq) {
    constexpr std::array sine{
        0, 1598, 3135, 4551, 5793, 6811, 7568, 8035, 8192, 8035, 7568, 6811, 5793, 4551, 3135, 1598,
        0,-1598,-3135,-4551,-5793,-6811,-7568,-8035,-8192,-8035,-7568,-6811,-5793,-4551,-3135,-1598};
    const unsigned step = 1 + seq / 50 % 2;
    std::array<std::uint8_t, 640> bytes;
    for (unsigned i = 0; i < 320; ++i) {
        const auto sample = static_cast<std::uint16_t>(sine[(i * step) % sine.size()]);
        bytes[2 * i] = static_cast<std::uint8_t>(sample);
        bytes[2 * i + 1] = sample >> 8;
    }
    return bytes;
}

inline bool jpeg(Payload frame) {
    return frame.size() >= 4 && frame[0] == 0xff && frame[1] == 0xd8 &&
           frame[frame.size() - 2] == 0xff && frame.back() == 0xd9;
}

}  // namespace media_signal
