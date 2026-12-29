#pragma once

#include "storage.hpp"

#include <esp_partition.h>

namespace offline {

// One owner serializes all access. Reopen after any ambiguous write failure.
class FlashRing {
public:
    FlashRing() = default;
    FlashRing(const FlashRing&) = delete;
    FlashRing& operator=(const FlashRing&) = delete;

    [[nodiscard]] Status open();
    [[nodiscard]] Status append(const Sample& sample);
    [[nodiscard]] Next oldest();
    [[nodiscard]] Status acknowledge(Id id);
    [[nodiscard]] std::uint32_t size() const { return count_; }
    [[nodiscard]] std::uint32_t capacity() const;
    [[nodiscard]] Metrics metrics() const { return metrics_; }

private:
    [[nodiscard]] Status recover();
    [[nodiscard]] Status rotate();
    [[nodiscard]] Status install(unsigned serial);
    [[nodiscard]] Status program(unsigned offset, const void* source, unsigned bytes);
    [[nodiscard]] Status mark(unsigned offset, bool started);
    [[nodiscard]] Status finish(unsigned sector);

    const esp_partition_t* partition_{};
    Metrics metrics_{};
    unsigned serial_{}, used_{}, head_{}, count_{};
    bool ready_{};
};

}  // namespace offline
