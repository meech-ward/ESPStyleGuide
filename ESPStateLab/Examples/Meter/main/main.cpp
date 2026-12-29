#include <recording/recorder.hpp>

#include <cstdio>
#include <initializer_list>
#include <optional>

namespace {

using recording::Reading;
using recording::Recorder;
using recording::Status;

struct Meter {
    std::optional<Reading> latest;
    unsigned total = 0;

    void receive(Reading reading) {
        latest = reading;
        ++total;
    }
};

void show(const Meter& meter) {
    if (meter.latest) {
        std::printf("Display %u mV\n", static_cast<unsigned>(meter.latest->millivolts));
    }
}

void drain(auto& recorder) {
    for (;;) {
        const auto item = recorder.poll();
        if (const auto* reading = std::get_if<Reading>(&item)) {
            std::printf(" %u", static_cast<unsigned>(reading->millivolts));
            continue;
        }
        switch (std::get<Status>(item)) {
            case Status::waiting:  std::puts(" waiting");  return;
            case Status::finished: std::puts(" finished"); return;
            case Status::overflow: std::puts(" overflow"); return;
        }
    }
}

}  // namespace

extern "C" void app_main() {
    Meter meter;
    meter.receive({58});
    show(meter);

    // Neither recording gets a replay of the existing display value.
    Recorder<2> short_log;
    Recorder<3> full_log;
    for (const auto reading : {Reading{60}, Reading{60}, Reading{61}}) {
        meter.receive(reading);
        short_log.offer(reading);
        full_log.offer(reading);
    }
    short_log.finish();
    full_log.finish();

    show(meter);
    std::printf("Two slots  ");
    drain(short_log);
    std::printf("Three slots");
    drain(full_log);
    std::printf("Meter received %u readings\n", meter.total);
}
