#pragma once

#include <cstddef>
#include <limits>
#include <mutex>

namespace control {

// IDF 6.1.1's WebSocket writer considers any nonnegative return a success.
// Complete this header or payload before allowing the next one through.
[[nodiscard]] int send_complete(const char* data, std::size_t size, auto send_part) {
    if (size > static_cast<std::size_t>(std::numeric_limits<int>::max())) {
        return -1;
    }
    std::size_t offset{};
    while (offset < size) {
        const auto sent = send_part(data + offset, size - offset, offset != 0);
        if (sent <= 0 || static_cast<std::size_t>(sent) > size - offset) {
            return -1;
        }
        offset += static_cast<std::size_t>(sent);
    }
    return static_cast<int>(size);
}

// Serialize Wi-Fi loss and command effects. The same mutex protects local
// state snapshots and the LED monitor. Never hold it across network I/O.
class CommandGate {
public:
    std::mutex mutex;

    [[nodiscard]] unsigned generation() {
        const std::lock_guard lock{mutex};
        return generation_;
    }

    void disconnected(auto release) {
        const std::lock_guard lock{mutex};
        ++generation_;
        release();
    }

    [[nodiscard]] bool commit(unsigned network, auto action) {
        const std::lock_guard lock{mutex};
        if (network != generation_) {
            return false;
        }
        action();
        return true;
    }

private:
    unsigned generation_{};
};

}  // namespace control
