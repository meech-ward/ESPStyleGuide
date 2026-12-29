#pragma once

#include <cstdint>
#include <span>

namespace stream {

// The letter is also the station's USB command.
enum class Writes : char { split = 'S', immediate = 'N', joined = 'J', batched = 'F' };

// Count whole messages staged locally or verified by the AP. Only a matching
// application ACK followed by EOF means the sender can claim delivery.
struct Result {
    std::uint32_t run{};
    std::uint32_t bytes{};
    std::int64_t elapsed_us{};
    int error{};
};

// One connection per trial, one owner per board. The deadline includes
// connect/accept. Elapsed time starts once the connection opens.
[[nodiscard]] Result send(const char* peer, std::uint32_t run, unsigned fps = 5,
                          unsigned timeout_ms = 30000, std::uint16_t port = 42224,
                          Writes writes = Writes::split);
[[nodiscard]] Result receive(const char* local, unsigned timeout_ms = 30000,
                             std::uint16_t port = 42224);

// AP only. The payload is borrowed until return. Keep this hook bounded.
// An ACK confirms the AP's validation, independent of optional recording.
void observe(std::uint32_t run, bool video, std::uint32_t seq, std::span<const std::uint8_t> payload);

}  // namespace stream
