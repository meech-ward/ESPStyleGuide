#include "entry.hpp"

#if defined(NDEBUG)
#error Run the checks with assertions enabled
#endif

#include <cassert>
#include <climits>
#include <cstdio>

namespace {
using namespace display;

Edit slider(int percent, [[maybe_unused]] Snapshot shown) {
    Edit edit{Source::web, percent};
#if defined(REVISED)
    edit.shown_revision = shown.revision;
#endif
    return edit;
}

#if !defined(DIRECT)
Result finish(std::uint32_t id) {
    const auto done = step();
    assert(done && done->id == id);
    return done->result;
}
#endif

Result send(Edit edit) {
#if defined(DIRECT)
    return change(edit);
#else
    const auto before = read();
    assert(offer({7, edit}));
    assert(read().percent == before.percent);
    const auto result = finish(7);
    assert(!step());
    return result;
#endif
}

void boundaries() {
    assert(read().percent == 50);
    for (const auto source : {Source::panel, Source::web}) {
        for (int percent = -2; percent <= 260; ++percent) {
            const auto before = read();
            const auto edit = source == Source::panel ? Edit{source, percent} : slider(percent, before);
            const auto applied = send(edit);
            const bool valid = percent >= 0 && percent <= 100;
            if (!valid) {
                assert(applied == std::unexpected(Error::range));
            } else {
                assert(applied);
            }
            assert(read().percent == (valid ? percent : before.percent));
#if defined(REVISED)
            assert(read().revision == before.revision + (valid && before.percent != percent));
#endif
        }
    }
    assert(send(slider(INT_MAX, read())) == std::unexpected(Error::range));
    assert(send({Source::panel, INT_MIN}) == std::unexpected(Error::range));
}

void two_writers() {
    const auto shown = read();
    const auto remote = slider(90, shown);
    const Edit local{Source::panel, 30};
    const Edit off{Source::panel, 0};
#if defined(DIRECT)
    assert(send(local));
    const auto result = send(remote);
#else
    assert(!step());
    assert(offer({10, local}));
    assert(offer({11, remote}));
    assert(!offer({12, off}));
    assert(read().percent == shown.percent);
    assert(finish(10));
    assert(read().percent == 30);
    assert(offer({12, off}));
    const auto result = finish(11);
#endif
#if defined(REVISED)
    assert(result == std::unexpected(Error::stale));
    assert(read().percent == 30 && read().revision == shown.revision + 1);
#else
    assert(result && read().percent == 90);
#endif
#if defined(DIRECT)
    assert(send(off));
#else
    assert(finish(12));
    assert(!step());
#endif
    assert(read().percent == 0);
    assert(send(slider(90, read())));
    assert(read().percent == 90);
}

#if defined(REVISED)
void revision_rules() {
    const auto shown = read();
    assert(send(slider(90, shown)));
    assert(read().revision == shown.revision);
    assert(send({Source::panel, 20}));
    assert(send({Source::panel, 90}));
    assert(send(slider(90, shown)) == std::unexpected(Error::stale));
    assert(send(slider(-1, shown)) == std::unexpected(Error::range));
    assert(read().revision == shown.revision + 2 && read().percent == 90);

    Snapshot last{90, UINT32_MAX};
    assert(apply(last, slider(90, last)));
    assert(apply(last, {Source::panel, 20}) == std::unexpected(Error::exhausted));
    assert(last.percent == 90 && last.revision == UINT32_MAX);
}
#endif
}  // namespace

int main() {
    boundaries();
    two_writers();
#if defined(REVISED)
    revision_rules();
#endif
    std::puts("passed");
}
