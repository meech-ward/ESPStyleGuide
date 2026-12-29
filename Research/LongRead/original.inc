    if (context->op == BLE_GATT_ACCESS_OP_READ_CHR) {
        std::string text;
        {
            const std::lock_guard lock{state_lock};
            text = room::snapshot_for_new_viewer(monitor);
        }
        if (context->offset > text.size()) {
            return BLE_ATT_ERR_INVALID_OFFSET;
        }
        const auto* data = reinterpret_cast<const std::uint8_t*>(text.data()) + context->offset;
        const auto length = text.size() - context->offset;
        return os_mbuf_append(context->om, data, length) == 0 ? 0 : BLE_ATT_ERR_INSUFFICIENT_RES;
    }
