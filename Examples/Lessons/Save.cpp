#include <cstdint>
#include <cstdio>
#include <expected>

namespace {

using Ppm = std::uint16_t;

enum class SaveError { before_write, may_have_written };
enum class Outcome { none, rejected, not_saved, uncertain, saved };

struct Limit {
    Ppm applied;
    Outcome latest = Outcome::none;
    bool persistence_uncertain = false;
};

// One synchronous writer. The store owns recovery before the next write.
void change(Limit& limit, Ppm requested, auto& store) {
    if (requested != 0 && (requested < 400 || requested > 5000)) {
        limit.latest = Outcome::rejected;
        return;
    }

    if (const auto saved = store.write(requested); !saved) {
        if (saved.error() == SaveError::may_have_written) {
            limit.persistence_uncertain = true;
            limit.latest = Outcome::uncertain;
        } else {
            limit.latest = Outcome::not_saved;
        }
        return;
    }

    limit = Limit{.applied = requested, .latest = Outcome::saved};
}

enum class Step { fail_before_write, keep_new, keep_old, confirm };

struct FakeStore {
    Ppm stored;
    Step next;
    unsigned calls = 0;

    [[nodiscard]] std::expected<void, SaveError> write(Ppm value) {
        ++calls;
        if (next == Step::fail_before_write) {
            return std::unexpected(SaveError::before_write);
        }
        if (next != Step::keep_old) {
            stored = value;
        }
        if (next != Step::confirm) {
            return std::unexpected(SaveError::may_have_written);
        }
        return {};
    }
};

[[nodiscard]] bool exercise(Step first, Ppm after_restart) {
    FakeStore store{400, first};
    Limit limit{store.stored};
    change(limit, 900, store);
    if (limit.applied != 400 || limit.latest != Outcome::uncertain ||
        !limit.persistence_uncertain || store.calls != 1) {
        return false;
    }

    change(limit, 399, store);
    if (limit.applied != 400 || limit.latest != Outcome::rejected ||
        !limit.persistence_uncertain || store.calls != 1) {
        return false;
    }

    store.next = Step::fail_before_write;
    change(limit, 5000, store);
    if (limit.applied != 400 || limit.latest != Outcome::not_saved ||
        !limit.persistence_uncertain || store.calls != 2) {
        return false;
    }

    // Two continuations from here. Restart now, or keep running and retry.
    const Limit restored{store.stored};
    if (restored.applied != after_restart || restored.latest != Outcome::none ||
        restored.persistence_uncertain) {
        return false;
    }

    store.next = Step::confirm;
    change(limit, 400, store);
    if (limit.applied != 400 || limit.latest != Outcome::saved ||
        limit.persistence_uncertain || store.stored != 400 || store.calls != 3) {
        return false;
    }

    change(limit, 0, store);
    return limit.applied == 0 && limit.latest == Outcome::saved &&
           !limit.persistence_uncertain && store.stored == 0 && store.calls == 4;
}

}  // namespace

int main() {
    if (!exercise(Step::keep_old, 400) || !exercise(Step::keep_new, 900)) {
        std::puts("Failed to separate the request, applied limit and saved value.");
        return 1;
    }
    std::puts("Both simulated restart values and same-limit retries passed.");
}
