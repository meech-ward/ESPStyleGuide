#pragma once

#include "storage.hpp"

#include <esp_partition.h>
#include <lfs.h>

namespace offline {

// One task owns the mount, caches, file access and in-memory cursor.
class LittleFs {
public:
    LittleFs() = default;
    LittleFs(const LittleFs&) = delete;
    LittleFs& operator=(const LittleFs&) = delete;
    ~LittleFs();

    [[nodiscard]] Status open();
    [[nodiscard]] Status append(const Sample& sample);
    [[nodiscard]] Next oldest();
    [[nodiscard]] Status acknowledge(Id id);
    [[nodiscard]] std::uint32_t size() const { return count_; }
    [[nodiscard]] std::uint32_t capacity() const { return 48 * per_file; }
    [[nodiscard]] Metrics metrics() const { return metrics_; }

private:
    static constexpr unsigned per_file = 80;
    static constexpr unsigned sector = 4096;

    [[nodiscard]] Status mount();
    [[nodiscard]] Status scan();
    [[nodiscard]] Next read(const char* name, unsigned first, unsigned count);
    [[nodiscard]] std::unexpected<Error> stop(Error error);
    void close();

    const esp_partition_t* partition_{};
    Metrics metrics_{};
    lfs_t fs_{};
    lfs_config config_{};
    lfs_file_config file_config_{};
    alignas(4) std::byte reads_[256]{}, writes_[256]{}, file_[256]{}, lookahead_[8]{};
    std::uint32_t head_{}, first_{}, count_{};
    bool mounted_{};
};

}  // namespace offline
