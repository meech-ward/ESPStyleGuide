#pragma once

#include <algorithm>
#include <array>
#include <cstdint>
#include <cstdlib>
#include <expected>
#include <memory>
#include <span>

namespace preview {

enum class Refusal { busy, no_memory };

// One HTTPD task sends one reply at a time. Borrow the scratch space only
// until that synchronous send returns. A later NEXT overwrites the bytes.
class Viewers {
public:
    static constexpr unsigned capacity = 2;
    using Bytes = std::span<std::uint8_t>;

    explicit Viewers(std::size_t bytes) : bytes_{bytes} {}

    [[nodiscard]] std::expected<Bytes, Refusal> acquire(int socket, auto allocate) {
        if (std::ranges::find(sockets_, socket) == sockets_.end()) {
            auto available = std::ranges::find(sockets_, -1);
            if (available == sockets_.end()) {
                return std::unexpected(Refusal::busy);
            }
            if (!scratch_) {
                scratch_.reset(allocate(bytes_));
                if (!scratch_) {
                    return std::unexpected(Refusal::no_memory);
                }
            }
            *available = socket;
        }
        return Bytes{scratch_.get(), bytes_};
    }

    void release(int socket) {
        if (auto slot = std::ranges::find(sockets_, socket); slot != sockets_.end()) {
            *slot = -1;
            if (active() == 0) {
                scratch_.reset();
            }
        }
    }

    [[nodiscard]] unsigned active() const {
        return capacity - std::ranges::count(sockets_, -1);
    }

private:
    struct Release {
        void operator()(std::uint8_t* bytes) const { std::free(bytes); }
    };
    const std::size_t bytes_;
    std::array<int, capacity> sockets_{-1, -1};
    std::unique_ptr<std::uint8_t, Release> scratch_;
};

}  // namespace preview
