#include <algorithm>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <initializer_list>
#include <optional>

namespace {

using namespace std::chrono_literals;
using Time = std::chrono::milliseconds;  // Elapsed on one simulated monotonic clock.

struct Snapshot {
    unsigned revision;
    bool warning;
};

struct Frame {
    unsigned session;
    Snapshot snapshot;
};

enum class Send { complete, failed };
enum class Phase { closed, waiting, sending, current };

// One event loop calls these methods. Posting copies a frame and never calls back inline.
class Viewer {
public:
    void connect(Time now) {
        ++session_;
        schedule(now);
    }

    void publish(bool warning, Time now) {
        latest_ = {latest_.revision + 1, warning};
        if (phase_ == Phase::current) {
            schedule(now);
        }
    }

    [[nodiscard]] Phase phase() const { return phase_; }

    [[nodiscard]] std::optional<Time> wake_at() const {
        if (phase_ == Phase::waiting) {
            return due_;
        }
        return std::nullopt;
    }

    void wake(Time now, auto& http) {
        if (phase_ != Phase::waiting || now < due_) {
            return;
        }
        if (now >= expires_) {
            phase_ = Phase::closed;
            return;
        }
        if (http.post(Frame{session_, latest_})) {
            phase_ = Phase::sending;
            return;
        }
        due_ = std::min(expires_, now + delay_);
        delay_ = std::min(40ms, delay_ * 2);
    }

    void finish(Frame frame, Send result, Time now) {
        if (phase_ != Phase::sending || frame.session != session_) {
            return;
        }
        if (result == Send::failed) {
            phase_ = Phase::closed;
            return;
        }
        if (frame.snapshot.revision == latest_.revision) {
            phase_ = Phase::current;
            return;
        }
        schedule(now);
    }

private:
    void schedule(Time now) {
        phase_ = Phase::waiting;
        due_ = now;
        expires_ = now + 125ms;
        delay_ = 10ms;
    }

    Snapshot latest_{0, false};
    unsigned session_{};
    Phase phase_{Phase::closed};
    Time due_{}, expires_{}, delay_{};
};

void require(bool ok, const char* message) {
    if (!ok) {
        std::fprintf(stderr, "%s\n", message);
        std::exit(EXIT_FAILURE);
    }
}

struct FakeHttp {
    unsigned posts{};
    bool full{};
    std::optional<Frame> queued;

    [[nodiscard]] bool post(Frame frame) {
        ++posts;
        if (full || queued) {
            return false;
        }
        queued = frame;
        return true;
    }

    [[nodiscard]] Frame take() {
        require(queued.has_value(), "expected a queued frame");
        const auto frame = *queued;
        queued.reset();
        return frame;
    }
};

void refused_then_quiet() {
    Viewer viewer;
    FakeHttp http;
    viewer.connect(0ms);
    viewer.wake(0ms, http);
    const auto initial = http.take();
    require(!initial.snapshot.warning && initial.snapshot.revision == 0, "wrong initial state");
    viewer.finish(initial, Send::complete, 1ms);

    http.full = true;
    viewer.publish(true, 2ms);
    viewer.wake(2ms, http);
    http.full = false;  // No further publication to wake the owner.
    require(!http.queued && viewer.wake_at() == 12ms, "lost the retry");
    viewer.wake(11ms, http);
    require(http.posts == 2, "retried early");
    viewer.wake(12ms, http);
    const auto active = http.take();

    viewer.publish(false, 13ms);
    viewer.publish(true, 14ms);
    viewer.wake(15ms, http);
    require(http.posts == 3 && !viewer.wake_at(), "posted twice during one send");
    require(active.snapshot.warning && active.snapshot.revision == 1, "changed queued bytes");
    viewer.finish(active, Send::complete, 16ms);
    require(viewer.wake_at() == 16ms, "lost an edit during the send");
    viewer.wake(16ms, http);
    const auto newest = http.take();
    require(newest.snapshot.warning && newest.snapshot.revision == 3, "sent an old revision");
    viewer.finish(newest, Send::complete, 17ms);
    require(viewer.phase() == Phase::current && !viewer.wake_at(), "kept sending");
}

void refusal_budget() {
    Viewer viewer;
    FakeHttp http;
    http.full = true;
    viewer.connect(0ms);
    for (const auto due : {0ms, 10ms, 30ms, 70ms, 110ms}) {
        require(viewer.wake_at() == due, "backoff changed");
        viewer.wake(due, http);
        viewer.publish(true, due + 1ms);  // Edits cannot restart the budget.
    }
    require(viewer.wake_at() == 125ms, "retry crossed the deadline");
    http.full = false;
    viewer.wake(125ms, http);
    require(http.posts == 5 && viewer.phase() == Phase::closed, "posted at expiry");
}

void failed_send() {
    Viewer viewer;
    FakeHttp http;
    viewer.connect(0ms);
    viewer.wake(0ms, http);
    viewer.publish(true, 1ms);
    viewer.finish(http.take(), Send::failed, 2ms);
    require(viewer.phase() == Phase::closed && !viewer.wake_at(), "reused broken stream");

    viewer.connect(3ms);
    viewer.wake(3ms, http);
    const auto old = http.take();
    require(old.snapshot.warning, "reconnect missed latest state");
    viewer.connect(4ms);  // Replace this reader before its completion arrives.
    viewer.wake(4ms, http);
    const auto replacement = http.take();
    viewer.finish(old, Send::failed, 5ms);
    require(viewer.phase() == Phase::sending, "old failure closed new reader");
    viewer.finish(replacement, Send::complete, 6ms);
    require(viewer.phase() == Phase::current, "replacement never caught up");
}

}  // namespace

int main() {
    refused_then_quiet();
    refusal_budget();
    failed_send();
    std::puts("Silent retry, in-flight edits, admission deadline and reconnect passed.");
}
