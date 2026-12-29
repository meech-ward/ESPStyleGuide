#pragma once

#include "stream.hpp"

namespace datagram {

enum class Pacing { consecutive, spread };

// One owner and one ten-second trial per call, AP first. Bytes count complete
// payloads verified on the AP. Agree on a fresh run before starting either
// endpoint. Without a valid summary, the sender cannot know what arrived.
[[nodiscard]] stream::Result send(const char* peer, std::uint32_t run, Pacing pacing);
[[nodiscard]] stream::Result receive(const char* local, std::uint32_t run);

}  // namespace datagram
