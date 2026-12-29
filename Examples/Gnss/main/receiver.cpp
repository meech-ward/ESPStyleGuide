#include "receiver.hpp"

#include <algorithm>
#include <charconv>
#include <ranges>

namespace gnss {
namespace {

using Field = std::string_view;

bool valid_checksum(Field line) {
    // Includes the leading '$' and trailing CR. LF has already been consumed.
    if (line.size() < 10 || !line.ends_with('\r') || line.find('*') != line.size() - 4) {
        return false;
    }
    unsigned checksum{};
    const auto* end = line.data() + line.size() - 1;
    const auto [next, error] = std::from_chars(end - 2, end, checksum, 16);
    if (error != std::errc{} || next != end) {
        return false;
    }
    for (const char c : line.substr(1, line.size() - 5)) {
        if (c < ' ' || c > '~') {
            return false;
        }
        checksum ^= static_cast<unsigned>(c);
    }
    return checksum == 0;
}

bool digits(Field text) {
    return !text.empty() && std::ranges::all_of(text, [](char c) { return '0' <= c && c <= '9'; });
}

bool decimal(Field text, std::size_t whole) {
    return text.size() > whole && text[whole] == '.' && digits(text.substr(0, whole)) &&
           digits(text.substr(whole + 1));
}

bool coordinate(Field text, Field limit) {
    const auto width = limit.size();
    if (!decimal(text, width + 2) || text[width] >= '6') {
        return false;
    }
    const auto degrees = text.substr(0, width);
    return degrees < limit || (degrees == limit && text.find_first_not_of("0.", width) == Field::npos);
}

// Only the fields needed to decide whether this 1 Hz GGA claims a usable fix.
bool valid_position(const std::array<Field, 15>& fields) {
    const auto time = fields[1];
    return decimal(time, 6) && time.substr(0, 2) <= "23" && time[2] < '6' && time[4] < '6' &&
           coordinate(fields[2], "90") && (fields[3] == "N" || fields[3] == "S") &&
           coordinate(fields[4], "180") && (fields[5] == "E" || fields[5] == "W") &&
           fields[7].size() == 2 && digits(fields[7]) && fields[7] != "00";
}

}  // namespace

void Receiver::finish(Field line, std::int64_t now_ms) {
    if (!valid_checksum(line)) {
        ++counts_.rejected;
        return;
    }
    const auto payload = line.substr(1, line.size() - 5);
    const auto name = payload.substr(0, payload.find(','));
    if (name != "GNGGA" && name != "GPGGA" && name != "GLGGA" && name != "BDGGA") {
        ++counts_.other;
        return;
    }

    std::array<Field, 15> fields;
    std::size_t count{};
    for (const auto part : payload | std::views::split(',')) {
        if (count == fields.size()) {
            ++counts_.rejected;
            return;
        }
        fields[count++] = Field{part};
    }
    if (count != fields.size()) {
        ++counts_.rejected;
        return;
    }

    const auto quality = fields[6];
    if (quality == "0" || quality == "6") {
        state_ = quality == "0" ? State::no_fix : State::estimated;
    } else if ((quality == "1" || quality == "2") && valid_position(fields)) {
        // A stuck receiver repeating the last UTC second cannot extend its lifetime.
        unsigned second{};
        const char* utc = fields[1].data();
        std::from_chars(utc, utc + 6, second);
        if (fix_second_ == second) {
            ++counts_.repeats;
            return;
        }
        fix_second_ = second;
        state_ = State::fix;
        ++counts_.fixes;
    } else {
        ++counts_.rejected;
        return;
    }
    last_report_ms_ = now_ms;
    ++counts_.reports;
}

void Receiver::feed(Field bytes, std::int64_t now_ms) {
    if (used_ && now_ms - started_ms_ >= timeout_ms) {
        ++counts_.rejected;
        used_ = 0;
    }
    for (const char c : bytes) {
        if (c == '$') {
            if (used_) {
                ++counts_.rejected;
            }
            started_ms_ = now_ms;
            used_ = 0;
        } else if (!used_) {
            continue;
        } else if (c == '\n') {
            finish({line_.data(), used_}, now_ms);
            used_ = 0;
            continue;
        } else if (used_ == line_.size()) {
            ++counts_.rejected;
            used_ = 0;
            continue;
        }
        line_[used_++] = c;
    }
}

State Receiver::state(std::int64_t now_ms) const {
    return now_ms - last_report_ms_ >= timeout_ms ? State::timeout : state_;
}

}  // namespace gnss
