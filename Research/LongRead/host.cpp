// Exercise the device's append paths using strings for mbufs. Model the
// offset application in ble_gatts_val_access and the ATT payload limit.
#include "frames.hpp"

#include <cassert>
#include <cstdio>
#include <cstdlib>
#include <mutex>

namespace {
constexpr int BLE_GATT_ACCESS_OP_READ_CHR = 0;
constexpr int BLE_ATT_ERR_READ_NOT_PERMITTED = 2;
constexpr int BLE_ATT_ERR_INVALID_OFFSET = 7;
constexpr int BLE_ATT_ERR_INSUFFICIENT_RES = 17;
struct ble_gatt_access_ctxt {
    int op;
    std::uint16_t offset;
    std::string* om;
};

int os_mbuf_append(std::string* out, const void* data, std::size_t length) {
    out->append(static_cast<const char*>(data), length);
    return 0;
}

fixture::Session session;
#include "append.inc"

std::string read_at(std::size_t mtu) {
    std::string result;
    do {
        std::string value;
        ble_gatt_access_ctxt request{BLE_GATT_ACCESS_OP_READ_CHR, std::uint16_t(result.size()), &value};
        assert(append(&request) == 0);
        assert(request.offset <= value.size());
        const auto chunk = value.substr(request.offset, mtu - 1);
        result += chunk;
        if (chunk.size() < mtu - 1) {
            return result;
        }
    } while (result.size() < 512);
    std::abort();
}
}  // namespace

int main() {
    using fixture::Mode;
    auto source = fixture::initial();
    const auto a = room::snapshot_for_new_viewer(source);
    fixture::convert(source);
    const auto b = room::snapshot_for_new_viewer(source);
    assert(a != b && a.size() == 100 && b.size() == 100);
    assert(a.starts_with("generation=2\n") && b.starts_with("generation=3\n"));
    assert(a.contains("co2=999\ntime_us=10") && a.contains("warning=off"));
    assert(b.contains("co2=1000\ntime_us=20") && b.contains("warning=on"));
    for (const auto choice : fixture::modes) {
        for (const auto mtu : {23u, 247u}) {
            session = fixture::Session{.selected = choice};
            const auto first = read_at(mtu);
            const auto second = read_at(mtu);
            const auto skipped = a.substr(0, 22) + a.substr(44, 22) + a.substr(88);
            const auto mixed = a.substr(0, 22) + b.substr(22);
            assert(mixed != a && mixed != b);
            const bool wrong = choice.mode == Mode::original && mtu == 23;
            const bool moving = choice.mode == Mode::moving && mtu == 23;
            const bool changed = choice.mode == Mode::moving || choice.mode == Mode::pinned;
            assert(first == (wrong ? skipped : moving ? mixed : a));
            assert(second == (changed ? b : first));
            std::printf("%s mtu=%u first=%zu second=%zu\n",
                        choice.command.data(), mtu, first.size(), second.size());
        }
    }
    std::string value;
    ble_gatt_access_ctxt stale{BLE_GATT_ACCESS_OP_READ_CHR, 22, &value};
    session.pinned.clear();
    assert(append(&stale) == BLE_ATT_ERR_INVALID_OFFSET);
    assert(value.empty());
}
