#include "settings.hpp"
#include "protocol.hpp"
#include "../../AirDisplay/main/reading.hpp"
#include <nvs.h>
#include <nvs_flash.h>

#include <chrono>
#include <climits>
#include <cstdlib>
#include <semaphore>
#include <thread>

namespace {
using namespace std::literals;
using room::Outcome;
using room::Warning;
using room::Service;
using room::Settings;

#define CHECK(expr) do { if (!(expr)) { std::fprintf(stderr, "%d: %s\n", __LINE__, #expr); std::abort(); } } while (0)

// Deliberately allow a change to be durable before a failing call returns.
struct Flash {
    bool mounted{}, open{}, wrong_type{}, pause{};
    int init{}, deinit{}, start{}, setter{}, commit{};
    unsigned closes{}, writes{}, commits{}, recoveries{};
    std::optional<std::uint16_t> value;
} flash;
std::binary_semaphore entered{0}, resume{0};

void storage() {
    for (const auto ppm : {0, 400, 5000}) {
        flash = {};
        flash.value = ppm;
        Settings store;
        Service s{1, store};
        CHECK(s.snapshot().limit == ppm && !s.snapshot().from_default);
        CHECK(flash.closes == 1 && !flash.open);
    }
    for (const int failure : {1, 2, 3, 4}) {
        flash = {};
        if (failure == 1) flash.init = 99;
        if (failure == 2) flash.start = 98;
        if (failure == 3) flash.wrong_type = true;
        if (failure == 4) flash.value = 5001;
        Settings store;
        Service s{1, store};
        CHECK(!s.snapshot().limit && !s.snapshot().from_default);
        CHECK(s.snapshot().storage_error && s.snapshot().uncertain && !flash.open);
        flash.init = flash.start = 0;
        CHECK(s.edit(1, 1, 888) == Outcome::saved);
        CHECK(s.snapshot().limit == 888 && !s.snapshot().uncertain && !s.snapshot().storage_error);
    }
    flash = {};
    flash.start = ESP_ERR_NVS_NOT_FOUND;
    Settings store;
    Service s{1, store};
    CHECK(s.snapshot().limit == 1000 && s.snapshot().from_default);
    flash.start = 87;
    CHECK(s.edit(1, 1, 400) == Outcome::failed);
    CHECK(!flash.writes && !s.snapshot().uncertain && s.snapshot().revision == 1);
    flash.start = 0;
    flash.setter = 86;
    CHECK(s.edit(1, 1, 650) == Outcome::uncertain);
    CHECK(!flash.commits && !flash.open && s.snapshot().limit == 1000);
    CHECK(s.snapshot().uncertain && s.snapshot().storage_error == 86 && flash.value == 650);
    CHECK(s.edit(1, 1, 650) == Outcome::conflict);
    flash.setter = 0;
    flash.deinit = 85;
    CHECK(s.edit(1, 2, 1000) == Outcome::failed);
    CHECK(s.snapshot().uncertain && flash.writes == 1);
    flash.deinit = 0;
    flash.commit = 84;
    CHECK(s.edit(1, 2, 800) == Outcome::uncertain);
    CHECK(s.snapshot().revision == 3 && flash.value == 800 && s.snapshot().limit == 1000);
    // A reboot could now see either value. Explicitly saving the current
    // live value must actually write it back before declaring convergence.
    flash.commit = 0;
    CHECK(s.edit(1, 3, 1000) == Outcome::saved);
    CHECK(!s.snapshot().uncertain && flash.value == 1000 && !s.snapshot().from_default);
    CHECK(flash.recoveries == 4 && flash.commits == 2 && !flash.open);
    flash.mounted = false;
    Settings restarted;
    Service next{2, restarted};
    CHECK(!next.snapshot().from_default && next.snapshot().limit == 1000);
    CHECK(next.edit(1, 1, 850) == Outcome::conflict);
}

void readings() {
    flash = {};
    Settings store;
    Service s{0x123a, store};
    char row[192];
    const auto panel = [&] {
        const auto body = room::display(row, s.snapshot(), 12'345);
        CHECK(body);
        const auto report = air::parse(*body);
        CHECK(report);
        return *report;
    };
    CHECK(!panel().sample && !panel().error && s.snapshot().warning(12'345) == Warning::unavailable);
    s.fault(-1);
    CHECK(!panel().sample && panel().error == -1);
    CHECK(s.record(1000, 1000, -222, 77).reading->sequence == 1);
    CHECK(s.snapshot().warning(12'345) == Warning::pending);
    CHECK(s.record(6000, 1000, -222, 77).reading->sequence == 2);
    CHECK(s.snapshot().warning(12'345) == Warning::active);
    CHECK(panel().sample->sequence == 2 && panel().age_ms == 6345 && !panel().error);
    CHECK(panel().sample->boot == 0x123a && panel().sample->temp_mc == -222);
    CHECK(s.edit(0x123a, 1, 1000) == Outcome::saved);
    CHECK(s.snapshot().warning(12'345) == Warning::active);
    s.fault(264);
    CHECK(s.snapshot().warning(12'345) == Warning::unavailable && !s.snapshot().streak);
    CHECK(panel().sample->ppm == 1000 && panel().error == 264);
    CHECK(s.record(11000, 2000, 0, 0).reading->sequence == 3);
    CHECK(s.snapshot().warning(12'345) == Warning::pending && !panel().error);
    CHECK(s.record(16000, 999, 0, 0).reading->sequence == 4);
    CHECK(s.snapshot().warning(12'345) == Warning::normal && !panel().age_ms);
    CHECK(s.edit(0x123a, 2, 0) == Outcome::saved);
    CHECK(s.snapshot().warning(12'345) == Warning::disabled);
}

void overlapping() {
    flash = {};
    Settings store;
    Service s{42, store};
    flash.pause = true;
    std::thread writer{[&] { CHECK(s.edit(42, 1, 700) == Outcome::saved); }};
    CHECK(entered.try_acquire_for(5s));
    CHECK(s.edit(42, 1, 1100) == Outcome::busy);
    const auto first = s.record(5000, 1200, 0, 0);
    CHECK(first.reading && first.reading->sequence == 1);
    CHECK(s.snapshot().warning(12'345) == Warning::pending && s.snapshot().limit == 1000);
    s.fault(259);
    resume.release();
    writer.join();
    CHECK(first.revision == 1 && first.limit == 1000 && first.streak == 1);
    CHECK(first.warning(5000) == Warning::pending && !first.sensor_error);
    const auto state = s.snapshot();
    CHECK(state.limit == 700 && state.revision == 2 && state.latest == Outcome::saved);
    CHECK(state.sensor_error == 259 && state.reading->sequence == 1 && !state.streak);
}

void wire() {
    flash = {};
    Settings store;
    Service s{0xabcde, store};
    CHECK(room::command(s, "GET") == Outcome::none);
    const std::string_view bad[] = {"", "GET ", "SET", "SET 00000000000abcde 1 800\0"sv,
        "SET abcde 1 800", "SET 00000000000abcde 4294967296 400", "SET 00000000000abcde 1 -1",
        "SET 00000000000abcde 1 399", "SET 00000000000abcde 1 5001", "SET 00000000000abcde 1 65536",
        "SET 00000000000abcde 1 400 ", "SET 00000000000abcde  1 400", "SET 00000000000abcde 1 "};
    for (const auto text : bad) CHECK(room::command(s, text) == Outcome::rejected);
    CHECK(s.snapshot().revision == 1 && !flash.writes);
    CHECK(room::command(s, "SET 00000000000abcde 1 400") == Outcome::saved);
    CHECK(s.record(0, 400, 0, 0).reading->sequence == 1 && s.snapshot().streak == 1);
    CHECK(room::command(s, "SET 00000000000abcde 2 5000") == Outcome::saved);
    CHECK(!s.snapshot().streak && s.snapshot().warning(0) == Warning::awaiting);
    CHECK(s.record(5000, 5000, 0, 0).reading->sequence == 2);
    CHECK(s.snapshot().warning(16'999) == Warning::pending);
    CHECK(s.snapshot().warning(17'000) == Warning::stale);
    CHECK(s.record(17'000, 5000, 0, 0).reading->sequence == 3);
    CHECK(s.snapshot().warning(17'000) == Warning::pending);
    CHECK(room::command(s, "SET 00000000000abcde 1 400") == Outcome::conflict);
    CHECK(s.snapshot().revision == 3 && flash.writes == 2);
    char bytes[640];
    auto state = s.snapshot();
    state.reading = room::Reading{UINT32_MAX, 0, UINT16_MAX, INT_MIN, UINT_MAX};
    state.revision = UINT32_MAX;
    state.latest = Outcome::uncertain;
    state.storage_error = state.sensor_error = INT_MIN;
    const room::Metrics metrics{UINT_MAX, UINT_MAX, UINT_MAX, UINT_MAX, UINT_MAX, UINT_MAX, UINT_MAX, UINT_MAX,
                                {"certificate", UINT_MAX, UINT_MAX, UINT_MAX}};
    auto encode = [&](std::span<char> out) { return room::json(out, state, UINT64_MAX, Outcome::uncertain, metrics); };
    const auto encoded = encode(bytes);
    CHECK(encoded && encoded->contains(R"("boot":"00000000000abcde")"));
    CHECK(encoded->contains(R"("age_ms":18446744073709551615)"));
    CHECK(encode({bytes, encoded->size() + 1}) && !encode({bytes, encoded->size()}) && !encode({}));
    CHECK(!room::display({bytes, 16}, state, 0));
}
}  // namespace

int nvs_flash_init_partition(const char* name) {
    CHECK(!flash.mounted && name == "room_cfg"sv);
    flash.mounted = !flash.init;
    return flash.init;
}
int nvs_flash_deinit_partition(const char* name) {
    CHECK(flash.mounted && !flash.open && name == "room_cfg"sv);
    ++flash.recoveries;
    flash.mounted = flash.deinit != 0;
    return flash.deinit;
}
int nvs_open_from_partition(const char* name, const char* group, nvs_open_mode_t, nvs_handle_t* handle) {
    CHECK(name == "room_cfg"sv && group == "monitor"sv && flash.mounted && !flash.open);
    flash.open = !flash.start;
    *handle = 42;
    return flash.start;
}
int nvs_get_u16(nvs_handle_t handle, const char* key, std::uint16_t* out) {
    CHECK(flash.open && handle == 42 && key == "limit"sv);
    if (!flash.value) return ESP_ERR_NVS_NOT_FOUND;
    *out = *flash.value;
    return ESP_OK;
}
int nvs_find_key(nvs_handle_t, const char*, nvs_type_t* out) {
    CHECK(flash.open);
    if (!flash.wrong_type) return ESP_ERR_NVS_NOT_FOUND;
    *out = NVS_TYPE_STR;
    return ESP_OK;
}
int nvs_set_u16(nvs_handle_t handle, const char* key, std::uint16_t ppm) {
    CHECK(flash.open && handle == 42 && key == "limit"sv);
    ++flash.writes;
    if (flash.pause) {
        entered.release();
        CHECK(resume.try_acquire_for(5s));
    }
    flash.value = ppm;
    return flash.setter;
}
int nvs_commit(nvs_handle_t) {
    CHECK(flash.open);
    ++flash.commits;
    return flash.commit;
}
void nvs_close(nvs_handle_t) {
    CHECK(flash.open);
    flash.open = false;
    ++flash.closes;
}

int main() {
    storage();
    readings();
    overlapping();
    wire();
    std::puts("RoomMonitor service, flash failure, concurrent edits, wire and panel checks passed.");
}
