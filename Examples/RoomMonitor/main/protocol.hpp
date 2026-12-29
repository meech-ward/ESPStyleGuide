#pragma once

#include "outbox_status.hpp"
#include "service.hpp"

#include <charconv>
#include <cstdio>
#include <span>
#include <string_view>

namespace room {

struct Metrics {
    unsigned queued{}, sent{}, dropped{}, failed{}, retries{};
    unsigned heap{}, min_heap{}, stack{};
    OutboxStatus outbox{};
};

// One text request and one direct reply. Replaying an accepted SET conflicts
// even if another writer has since changed the limit away and back.
[[nodiscard]] inline Outcome command(Service& service, std::string_view line) {
    if (line == "GET") {
        return Outcome::none;
    }
    if (!line.starts_with("SET ") || line.size() > 38) {
        return Outcome::rejected;
    }
    line.remove_prefix(4);
    const auto take = [&line](auto& value, int base) {
        const auto end = line.data() + line.size();
        const auto [next, error] = std::from_chars(line.data(), end, value, base);
        if (error != std::errc{} || next == end || *next != ' ') {
            return false;
        }
        line.remove_prefix(next - line.data() + 1);
        return true;
    };
    std::uint64_t boot{};
    std::uint32_t revision{};
    std::uint16_t ppm{};
    if (line.find(' ') != 16 || !take(boot, 16) || !take(revision, 10)) {
        return Outcome::rejected;
    }
    const auto end = line.data() + line.size();
    const auto [next, error] = std::from_chars(line.data(), end, ppm);
    if (error != std::errc{} || next != end) {
        return Outcome::rejected;
    }
    return service.edit(boot, revision, ppm);
}

// Each response is all or nothing. Leave room for snprintf's terminator.
[[nodiscard]] inline std::optional<std::string_view> format(std::span<char> out,
                                                           const char* pattern, auto... args) {
    const auto n = std::snprintf(out.data(), out.size(), pattern, args...);
    if (n < 0 || static_cast<std::size_t>(n) >= out.size()) {
        return std::nullopt;
    }
    return std::string_view{out.data(), static_cast<std::size_t>(n)};
}

[[nodiscard]] inline std::optional<std::string_view> display(std::span<char> out,
                                                            const Snapshot& s, std::uint64_t now) {
    if (!s.reading) {
        return format(out, "EMPTY error=%d", s.sensor_error);
    }
    const auto& r = *s.reading;
    return format(out, "SAMPLE boot=%016llx seq=%u ppm=%u temp_mc=%d rh_milli=%u age_ms=%llu error=%d",
                  static_cast<unsigned long long>(s.boot), unsigned(r.sequence), unsigned(r.ppm),
                  r.temp_mc, r.rh_milli, static_cast<unsigned long long>(r.age(now)), s.sensor_error);
}

[[nodiscard]] inline std::optional<std::string_view> json(std::span<char> out, const Snapshot& s,
                                                         std::uint64_t now, Outcome reply, Metrics m) {
    char limit[8] = "null";
    if (s.limit && !format(limit, "%u", unsigned(*s.limit))) {
        return std::nullopt;
    }
    char fields[144] = R"("ppm":null,"temp_mc":null,"rh_milli":null,"sequence":0,"age_ms":null)";
    if (s.reading) {
        const auto& r = *s.reading;
        if (!format(fields, R"("ppm":%u,"temp_mc":%d,"rh_milli":%u,"sequence":%u,"age_ms":%llu)",
                    unsigned(r.ppm), r.temp_mc, r.rh_milli, unsigned(r.sequence),
                    static_cast<unsigned long long>(r.age(now)))) {
            return std::nullopt;
        }
    }
    return format(out,
        R"({"boot":"%016llx","revision":%u,"limit":%s,"from_default":%s,"uncertain":%s,)"
        R"("latest":"%s","result":"%s",%s,"sensor_error":%d,"storage_error":%d,)"
        R"("warning":"%s","streak":%u,"uptime_ms":%llu,"queued":%u,"sent":%u,)"
        R"("dropped":%u,"failed":%u,"retries":%u,"heap":%u,"min_heap":%u,"stack":%u,)"
        R"("outbox":"%s","inbox_full":%u,"flash_full":%u,"unavailable":%u})",
        static_cast<unsigned long long>(s.boot), unsigned(s.revision), limit,
        s.from_default ? "true" : "false", s.uncertain ? "true" : "false",
        label(s.latest), label(reply), fields, s.sensor_error, s.storage_error,
        label(s.warning(now)), unsigned(s.streak), static_cast<unsigned long long>(now),
        m.queued, m.sent, m.dropped, m.failed, m.retries, m.heap, m.min_heap, m.stack,
        m.outbox.state, m.outbox.inbox_full, m.outbox.flash_full, m.outbox.unavailable);
}

}  // namespace room
