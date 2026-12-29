#pragma once

#include <fcntl.h>
#include <array>
#include <cerrno>
#include <cstddef>
#include <cstdint>
#include <expected>
#include <string_view>

namespace trial {

enum class Request { none, hello, create, refused };

class Console {
public:
    [[nodiscard]] Request accept(char byte) {
        if (byte != '\n') {
            // Longer than any valid command. Even a truncated line cannot match.
            if (used_ < line_.size()) {
                line_[used_++] = byte;
            }
            return Request::none;
        }
        std::string_view line{line_.data(), used_};
        used_ = 0;
        if (line.ends_with('\r')) {
            line.remove_suffix(1);
        }
        if (line == "HELLO") {
            return Request::hello;
        }
        if (line == "CREATE DISPOSABLE" && !attempted_) {
            attempted_ = true;
            return Request::create;
        }
        return line.empty() ? Request::none : Request::refused;
    }

private:
    std::array<char, 32> line_{};
    std::size_t used_{};
    bool attempted_{};
};

using Block = std::array<std::uint8_t, 4096>;
inline constexpr std::size_t blocks = 256;

struct Record {
    std::array<std::int64_t, blocks> write_us{}, read_us{};
    std::int64_t sync_us{};
    std::size_t accepted{}, verified{};
    int close_errno{}, unmount{}, release{};
};

struct Fault {
    const char* step;
    int code{};
};

using Status = std::expected<void, Fault>;

constexpr std::uint8_t pattern(std::size_t block, std::size_t offset) {
    // First two bytes encode the block and the 256-byte page within it.
    // Swapping any two whole sectors therefore changes the expected data.
    const auto page = offset / 256;
    return static_cast<std::uint8_t>(block + offset + (offset % 2 ? page : 0));
}

[[nodiscard]] Status write_blocks(auto& card, Block& data, Record& record) {
    for (std::size_t n = 0; n < blocks; ++n) {
        for (std::size_t i = 0; i < data.size(); ++i) {
            data[i] = pattern(n, i);
        }
        const auto start = card.now_us();
        const auto count = card.write(data);
        if (count < 0) {
            return std::unexpected(Fault{"write", errno});
        }
        record.write_us[n] = card.now_us() - start;
        record.accepted += count;
        if (std::size_t(count) != data.size()) {
            return std::unexpected(Fault{"short_write"});
        }
    }

    const auto start = card.now_us();
    const auto failure = card.sync();
    const auto code = failure ? errno : 0;
    record.sync_us = card.now_us() - start;
    if (failure) {
        return std::unexpected(Fault{"sync", code});
    }
    return {};
}

[[nodiscard]] Status verify(auto& card, Block& data, Record& record) {
    for (std::size_t n = 0; n < blocks; ++n) {
        const auto start = card.now_us();
        const auto count = card.read(data.data(), data.size());
        if (count < 0) {
            return std::unexpected(Fault{"read", errno});
        }
        record.read_us[n] = card.now_us() - start;
        if (std::size_t(count) != data.size()) {
            return std::unexpected(Fault{"short_read"});
        }
        for (std::size_t i = 0; i < data.size(); ++i) {
            if (data[i] != pattern(n, i)) {
                return std::unexpected(Fault{"mismatch"});
            }
        }
        record.verified += data.size();
    }

    const auto extra = card.read(data.data(), 1);
    if (extra != 0) {
        return std::unexpected(Fault{"eof", extra < 0 ? errno : 0});
    }
    return {};
}

// Close exactly once even on a failed transfer. Keep the earlier error too.
[[nodiscard]] Status transfer(auto& card, Block& data, Record& record) {
    if (card.open(O_WRONLY | O_CREAT | O_EXCL) < 0) {
        return std::unexpected(Fault{"create", errno});
    }
    auto result = write_blocks(card, data, record);
    if (card.close() < 0) {
        record.close_errno = errno;
        if (result) {
            return std::unexpected(Fault{"close_write", record.close_errno});
        }
    }
    if (!result) {
        return result;
    }

    if (card.open(O_RDONLY) < 0) {
        return std::unexpected(Fault{"reopen", errno});
    }
    result = verify(card, data, record);
    if (card.close() < 0) {
        record.close_errno = errno;
        if (result) {
            return std::unexpected(Fault{"close_read", record.close_errno});
        }
    }
    return result;
}

[[nodiscard]] Status run(auto& card, Block& data, Record& record) {
    // A nonzero default would copy the entire static record from flash.
    record.sync_us = -1;
    if (const auto error = card.start_bus()) {
        return std::unexpected(Fault{"bus", error});
    }
    const auto mount = card.mount();
    Status result;
    if (mount) {
        result = std::unexpected(Fault{"mount", mount});
    } else {
        result = transfer(card, data, record);
        record.unmount = card.unmount();
        if (record.unmount && result) {
            result = std::unexpected(Fault{"unmount", record.unmount});
        }
    }
    record.release = card.free_bus();
    if (record.release && result) {
        return std::unexpected(Fault{"release", record.release});
    }
    return result;
}

}  // namespace trial
