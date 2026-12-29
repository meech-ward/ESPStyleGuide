#pragma once

#include <charconv>
#include <cstdio>
#include <span>
#include <string_view>

namespace say {

// "SAY <session> <sequence> <text>" applies once in the current session.
// The message body contains only printable ASCII, checked by the adapter.
class Conversation {
public:
    void begin(unsigned session) {
        session_ = session;
        last_ = 0;
    }

    [[nodiscard]] std::size_t reply(std::string_view line, std::span<char> output) {
        auto write = [&](const char* text) {
            const int n = std::snprintf(output.data(), output.size(), "%s", text);
            return n > 0 && static_cast<std::size_t>(n) < output.size() ? n : 0;
        };
        unsigned session{}, sequence{};
        if (!line.starts_with("SAY ")) {
            return write("INVALID");
        }
        line.remove_prefix(4);
        if (!number(line, session) || !number(line, sequence) || line.empty()) {
            return write("INVALID");
        }
        if (session != session_) {
            return write("STALE");
        }
        if (sequence <= last_) {
            return write("ORDER");
        }
        const int n = std::snprintf(output.data(), output.size(), "OK %u %.*s",
                                    sequence, static_cast<int>(line.size()), line.data());
        if (n <= 0 || static_cast<std::size_t>(n) >= output.size()) {
            return 0;
        }
        last_ = sequence;
        return n;
    }

private:
    static bool number(std::string_view& line, unsigned& value) {
        const auto end = line.data() + line.size();
        const auto [ptr, error] = std::from_chars(line.data(), end, value);
        if (error != std::errc{} || ptr == end || *ptr != ' ') {
            return false;
        }
        line.remove_prefix(ptr - line.data() + 1);
        return true;
    }

    unsigned session_{};
    unsigned last_{};
};

}  // namespace say
