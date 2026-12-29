#include "radio.hpp"

#include <esp_timer.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>
#include <sx126x.h>

namespace pairlab {
namespace {
constexpr sx126x_mod_params_lora_t modulation{
    .sf = SX126X_LORA_SF8, .bw = SX126X_LORA_BW_500, .cr = SX126X_LORA_CR_4_5, .ldro = 0,
};
constexpr sx126x_pkt_params_lora_t framing{
    .preamble_len_in_symb = 12, .header_type = SX126X_LORA_PKT_EXPLICIT,
    .pld_len_in_bytes = Frame{}.size(), .crc_is_on = true, .invert_iq_is_on = false,
};
constexpr auto errors = SX126X_IRQ_CRC_ERROR | SX126X_IRQ_HEADER_ERROR;
constexpr auto events = SX126X_IRQ_TX_DONE | SX126X_IRQ_RX_DONE | SX126X_IRQ_TIMEOUT | errors;

Result<sx126x_irq_mask_t> completion(wio::Bus& bus, unsigned timeout_ms) {
    // The radio has its own timer. A missing DIO1 edge must not strand the owner.
    const auto limit = esp_timer_get_time() + (timeout_ms + 100) * 1000;
    while (!bus.irq()) {
        if (esp_timer_get_time() >= limit) {
            return std::unexpected("dio1-timeout");
        }
        vTaskDelay(1);
    }
    sx126x_irq_mask_t irq{};
    if (sx126x_get_and_clear_irq_status(&bus, &irq) != SX126X_STATUS_OK) {
        return std::unexpected("read-irq");
    }
    return irq;
}
}  // namespace

Result<void> configure(wio::Bus& bus) {
    constexpr auto ok = SX126X_STATUS_OK;
    if (sx126x_reset(&bus) != ok || sx126x_set_standby(&bus, SX126X_STANDBY_CFG_RC) != ok) {
        return std::unexpected("reset");
    }
    sx126x_chip_status_t status{};
    if (sx126x_get_status(&bus, &status) != ok || status.chip_mode != SX126X_CHIP_MODE_STBY_RC ||
        status.cmd_status == SX126X_CMD_STATUS_CMD_TIMEOUT ||
        status.cmd_status == SX126X_CMD_STATUS_CMD_PROCESS_ERROR ||
        status.cmd_status == SX126X_CMD_STATUS_CMD_EXEC_FAILURE) {
        return std::unexpected("standby");
    }

    // DIO3 powers the Wio TCXO. The delay is in 1/64 ms ticks.
    if (sx126x_set_dio3_as_tcxo_ctrl(&bus, SX126X_TCXO_CTRL_1_8V, 5 * 64) != ok ||
        sx126x_clear_device_errors(&bus) != ok ||
        sx126x_cal(&bus, SX126X_CAL_ALL) != ok || sx126x_cal_img(&bus, 0xe1, 0xe9) != ok ||
        sx126x_set_dio2_as_rf_sw_ctrl(&bus, true) != ok) {
        return std::unexpected("calibrate");
    }
    sx126x_pkt_type_t type{};
    if (sx126x_set_pkt_type(&bus, SX126X_PKT_TYPE_LORA) != ok ||
        sx126x_get_pkt_type(&bus, &type) != ok || type != SX126X_PKT_TYPE_LORA ||
        sx126x_set_rf_freq(&bus, frequency_hz) != ok ||
        sx126x_set_buffer_base_address(&bus, 0, 128) != ok ||
        sx126x_set_lora_mod_params(&bus, &modulation) != ok ||
        sx126x_set_lora_pkt_params(&bus, &framing) != ok ||
        sx126x_set_lora_sync_word(&bus, 0x12) != ok) {
        return std::unexpected("modem");
    }
    constexpr sx126x_pa_cfg_params_t pa{
        .pa_duty_cycle = 4, .hp_max = 7, .device_sel = 0, .pa_lut = 1,
    };
    if (sx126x_cfg_tx_clamp(&bus) != ok || sx126x_set_pa_cfg(&bus, &pa) != ok ||
        sx126x_set_tx_params(&bus, power_dbm, SX126X_RAMP_200_US) != ok ||
        sx126x_set_dio_irq_params(&bus, events, events, 0, 0) != ok ||
        sx126x_clear_irq_status(&bus, SX126X_IRQ_ALL) != ok) {
        return std::unexpected("power-irq");
    }
    sx126x_errors_mask_t faults{};
    if (sx126x_get_device_errors(&bus, &faults) != ok || faults != 0 || bus.irq()) {
        return std::unexpected("device-fault");
    }
    return {};
}

Result<void> transmit(wio::Bus& bus, Packet packet) {
    constexpr unsigned timeout_ms = 150;
    const auto bytes = encode(packet);
    if (bus.receive_path(false) != ESP_OK ||
        sx126x_write_buffer(&bus, 0, bytes.data(), bytes.size()) != SX126X_STATUS_OK ||
        sx126x_set_tx(&bus, timeout_ms) != SX126X_STATUS_OK) {
        return std::unexpected("start-tx");
    }
    const auto irq = completion(bus, timeout_ms);
    if (!irq) {
        return std::unexpected(irq.error());
    }
    if (*irq != SX126X_IRQ_TX_DONE) {
        return std::unexpected("tx-irq");
    }
    return {};
}

Result<std::optional<Reception>> receive(wio::Bus& bus, unsigned timeout_ms) {
    if (bus.receive_path(true) != ESP_OK || sx126x_set_rx(&bus, timeout_ms) != SX126X_STATUS_OK) {
        return std::unexpected("start-rx");
    }
    const auto irq = completion(bus, timeout_ms);
    if (!irq) {
        return std::unexpected(irq.error());
    }
    if (((*irq & SX126X_IRQ_RX_DONE) && sx126x_handle_rx_done(&bus) != SX126X_STATUS_OK) ||
        sx126x_set_standby(&bus, SX126X_STANDBY_CFG_RC) != SX126X_STATUS_OK ||
        bus.receive_path(false) != ESP_OK) {
        return std::unexpected("end-rx");
    }
    if (*irq & (errors | SX126X_IRQ_TIMEOUT)) {
        return std::nullopt;
    }
    if (*irq != SX126X_IRQ_RX_DONE) {
        return std::unexpected("rx-irq");
    }
    sx126x_rx_buffer_status_t rx{};
    sx126x_lora_cr_t coding{};
    bool crc{};
    if (sx126x_get_rx_buffer_status(&bus, &rx) != SX126X_STATUS_OK ||
        sx126x_get_lora_params_from_header(&bus, &coding, &crc) != SX126X_STATUS_OK) {
        return std::unexpected("rx-header");
    }
    Frame frame{};
    if (!crc || coding != modulation.cr || rx.pld_len_in_bytes != frame.size()) {
        return std::nullopt;
    }
    if (sx126x_read_buffer(&bus, rx.buffer_start_pointer, frame.data(), frame.size()) != SX126X_STATUS_OK) {
        return std::unexpected("rx-read");
    }
    const auto packet = decode(frame);
    if (!packet) {
        return std::nullopt;
    }
    sx126x_pkt_status_lora_t signal{};
    if (sx126x_get_lora_pkt_status(&bus, &signal) != SX126X_STATUS_OK) {
        return std::unexpected("rx-signal");
    }
    return Reception{*packet, signal.rssi_pkt_in_dbm, signal.snr_pkt_in_db};
}
}  // namespace pairlab
