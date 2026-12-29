#pragma once

#include <array>
#include <charconv>
#include <cstddef>
#include <expected>
#include <optional>
#include <string_view>
#include <system_error>

namespace wnb {

enum class Error { bad_header, line_too_long };

struct Event {
    enum class Kind { line, frame };
    Kind kind;
    std::string_view data;  // Borrowed until the decoder's next push or destruction.
};

class Decoder {
public:
    [[nodiscard]] bool partial() const {
        return used_ || frame_size_ || error_;
    }

    // A valid header switches the stream to binary for exactly N bytes.
    // Even an entire "OK\r\n" within those bytes belongs to the frame.
    [[nodiscard]] std::expected<std::optional<Event>, Error> push(char byte) {
        if (error_) {
            return std::unexpected(*error_);
        }
        if (frame_size_) {
            buffer_[used_++] = byte;
            if (used_ != frame_size_) {
                return std::nullopt;
            }
            const std::string_view frame{buffer_.data(), used_};
            frame_size_ = 0;
            used_ = 0;
            return Event{Event::Kind::frame, frame};
        }
        if (byte != '\n') {
            constexpr std::size_t max_line = 192;
            if (used_ > max_line || (used_ == max_line && byte != '\r')) {
                return stop(Error::line_too_long);
            }
            buffer_[used_++] = byte;
            return std::nullopt;
        }

        std::string_view line{buffer_.data(), used_};
        used_ = 0;
        if (line.ends_with('\r')) {
            line.remove_suffix(1);
        }
        if (line.empty()) {
            return std::nullopt;
        }
        if (!line.contains("+RXDATA")) {
            return Event{Event::Kind::line, line};
        }

        constexpr std::string_view prefix = "+RXDATA:";
        if (!line.starts_with(prefix)) {
            return stop(Error::bad_header);
        }
        const auto end = line.data() + line.size();
        const auto [after, ec] = std::from_chars(line.data() + prefix.size(), end, frame_size_);
        if (ec != std::errc{} || after != end || frame_size_ < 14 || frame_size_ > buffer_.size()) {
            return stop(Error::bad_header);
        }
        return std::nullopt;
    }

private:
    // Only the caller can establish a fresh stream boundary after a failure.
    std::unexpected<Error> stop(Error error) {
        error_ = error;
        return std::unexpected(error);
    }

    std::array<char, 512> buffer_{};
    std::size_t used_{};
    std::size_t frame_size_{};
    std::optional<Error> error_;
};

}  // namespace wnb
