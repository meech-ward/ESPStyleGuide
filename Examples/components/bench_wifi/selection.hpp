#pragma once

#include <atomic>
#include <cstdint>

namespace bench {

// The station task is the only address writer. A Wi-Fi event may interrupt
// either store. All increments are atomic on one counter, and a disconnect
// adds two so it never makes an in-progress address change appear stable.
class Selection {
public:
    void select(std::uint32_t ip) noexcept {
        if (ip != source()) {
            ++generation_;
            ip_.store(ip);
            ++generation_;
        }
    }

    void disconnected() noexcept { generation_.fetch_add(2); }

    [[nodiscard]] std::uint32_t source() const noexcept { return ip_.load(); }
    [[nodiscard]] std::uint32_t generation() const noexcept { return generation_.load(); }

private:
    // Station and event callbacks both run on tasks. Atomicity is required.
    // S3 builds with PSRAM do not promise lock-free operations at every address.
    std::atomic<std::uint32_t> ip_{};
    std::atomic<std::uint32_t> generation_{};
};

}  // namespace bench
