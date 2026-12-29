int original(ble_gatt_access_ctxt* context) {
    // Keep the source branch byte-for-byte, including its own lock.
    static std::mutex state_lock;
    const auto& monitor = session.monitor;
#include "original.inc"
    return BLE_ATT_ERR_READ_NOT_PERMITTED;
}

int append(ble_gatt_access_ctxt* context) {
    if (session.selected.mode == fixture::Mode::original) {
        return original(context);
    }
    if (context->op != BLE_GATT_ACCESS_OP_READ_CHR) {
        return BLE_ATT_ERR_READ_NOT_PERMITTED;
    }
    const auto bytes = session.read(context->offset);
    if (context->offset > bytes.size()) {
        return BLE_ATT_ERR_INVALID_OFFSET;
    }
    // NimBLE applies the offset after the callback. Give it the entire frame.
    if (os_mbuf_append(context->om, bytes.data(), bytes.size()) != 0) {
        return BLE_ATT_ERR_INSUFFICIENT_RES;
    }
    session.sent(context->offset);
    return 0;
}
