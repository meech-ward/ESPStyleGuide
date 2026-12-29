#pragma once

#include <chrono>
#include <cstddef>
#include <span>
#include <string_view>

namespace outbound {

inline constexpr std::size_t capacity = 128;

// All three calls run in order on the task calling run(). Both views are
// borrowed for one call. Return the reply length, or zero to end this link.
// Time starts when the first frame became readable to this task.
struct Handler {
    void (*connected)(unsigned session);
    std::size_t (*message)(unsigned session, std::string_view text,
                           std::chrono::milliseconds received, std::span<char> reply);
    void (*disconnected)(unsigned session);
};

// Test inside the application's lock just before claiming or changing state.
// True only for this live session on its original network and SOURCE. Also
// check the application's owner. Always clean up by ID in disconnected().
[[nodiscard]] bool current(unsigned session) noexcept;

// Once after bench_wifi_start(). SOURCE <IPv4> selects the peer for this
// boot. SOURCE 0.0.0.0 ends the current session and waits for a new peer.
[[noreturn]] void run(Handler handler);

}  // namespace outbound
