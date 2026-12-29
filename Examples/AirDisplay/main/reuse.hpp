#pragma once

#include "latest.hpp"

#include <cinttypes>
#include <cstdio>

namespace air {

struct FetchRow {
    unsigned n;
    bool reuse;
    bool carried;
    unsigned connects;
    FetchTiming timing;
    State status;
    bool kept;

    void print(int timeout_ms) const {
        const auto& t = timing;
        const auto result = status == State::offline ? "offline" :
                            status == State::invalid ? "invalid" : "ok";
        std::printf("FETCH n=%u mode=%s timeout_ms=%d carried=%d connects=%u"
                    " open_us=%" PRId64 " headers_us=%" PRId64 " body_us=%" PRId64
                    " total_us=%" PRId64 " status=%d result=%s kept=%d\n",
                    n, reuse ? "reuse" : "fresh", timeout_ms, carried, connects,
                    t.open_us, t.headers_us, t.body_us, t.open_us + t.headers_us + t.body_us,
                    t.status, result, kept);
    }
};

// One per HTTP client. Only the polling task and its synchronous callback
// use this object, which outlives cleanup of the handle.
class ReuseTrial {
public:
    static esp_err_t on_event(esp_http_client_event_t* event) {
        if (event->event_id == HTTP_EVENT_ON_CONNECTED) {
            ++static_cast<ReuseTrial*>(event->user_data)->connects_;
        }
        return ESP_OK;
    }

    [[nodiscard]] FetchRow poll(esp_http_client_handle_t client, unsigned n,
                                Snapshot& snapshot, std::uint64_t started_ms) {
        constexpr unsigned block = 12;
        const auto phase = ((n - 1) / block) % 4;
        const bool reuse = phase == 1 || phase == 2;
        const bool carried = kept_;
        connects_ = 0;
        FetchTiming timing;
        const auto report = fetch(client, &timing);
        snapshot.update(report, started_ms);
        // A well-formed but contradictory reading still fails the display's
        // identity check. Every block starts cold, including the second B.
        kept_ = reuse && n % block && report && snapshot.status != State::invalid &&
                esp_http_client_is_persistent_connection(client);
        return {n, reuse, carried, connects_, timing, snapshot.status, kept_};
    }

private:
    unsigned connects_{};
    bool kept_{};
};

}  // namespace air
