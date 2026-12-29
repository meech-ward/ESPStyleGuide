// The same external calls are exercised on the host and emitted in the C6 object.
#include "entry.hpp"

namespace display {

#if defined(SERVICE)
namespace {
constinit BacklightService service;
}

bool offer(Request request) { return service.offer(request); }
std::optional<Completion> step() { return service.step(); }
Snapshot read() { return service.read(); }

#else
namespace {
#if defined(OWNER)
constinit Backlight light;
Result set(Edit edit) { return light.set(edit); }
#else
constinit Snapshot state;
Result set(Edit edit) { return apply(state, edit); }
#endif
}  // namespace

Snapshot read() {
#if defined(OWNER)
    return light.read();
#else
    return state;
#endif
}

#if defined(DIRECT)
Result change(Edit edit) { return set(edit); }
#else
namespace {
constinit Inbox edits;
}

bool offer(Request request) { return edits.offer(request); }
std::optional<Completion> step() { return edits.step(set); }
#endif
#endif

}  // namespace display
