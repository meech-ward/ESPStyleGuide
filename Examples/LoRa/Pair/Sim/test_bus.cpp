#include "../main/bus.hpp"
#include <sx126x.h>

#include <cstdio>
#include <initializer_list>

namespace {
using namespace sim;
constexpr auto ok = SX126X_STATUS_OK;

void check_command(std::initializer_list<uint8_t> bytes) {
    assert(last && last->length == bytes.size() * 8);
    assert(std::memcmp(last->tx_buffer, bytes.begin(), bytes.size()) == 0);
}

void check_data() {
    wio::Bus bus;
    assert(bus.open() == ESP_OK && sx126x_reset(&bus) == ok);
    assert(sx126x_write_buffer(&bus, 7, nullptr, 0) == ok);
    check_command({0x0e, 7});
    assert(sx126x_read_buffer(&bus, 7, nullptr, 0) == ok);
    check_command({0x1e, 7, 0});
    response = {0xaa, 0x2a};
    sx126x_chip_status_t status{};
    assert(sx126x_get_status(&bus, &status) == ok);
    assert(status.chip_mode == SX126X_CHIP_MODE_STBY_RC);
    assert(status.cmd_status == SX126X_CMD_STATUS_CMD_EXEC_FAILURE);
    response = {0xaa, 0x22, 0x12, 0x34};
    sx126x_irq_mask_t mask{};
    assert(sx126x_get_irq_status(&bus, &mask) == ok && mask == 0x1234);
    check_command({0x12, 0, 0, 0});
    uint8_t data[62]{};
    response[63] = 0x56;
    assert(sx126x_read_buffer(&bus, 7, data, 61) == ok);
    assert(last->length == 512 && data[0] == 0x34 && data[60] == 0x56);
    assert(sx126x_write_buffer(&bus, 7, data, 1) == ok);
    check_command({0x0e, 7, 0x34});
    const int before = queued;
    assert(sx126x_read_buffer(&bus, 7, data, 62) != ok);
    assert(bus.error() == ESP_ERR_INVALID_SIZE && queued == before);
}

void check_busy() {
    wio::Bus bus;
    assert(bus.open() == ESP_OK);
    const int before = queued;
    levels[CONFIG_IDF_TARGET_ESP32C6 ? 21 : 40] = 1;
    const auto start = now_us;
    assert(sx126x_set_standby(&bus, SX126X_STANDBY_CFG_RC) != ok);
    assert(bus.error() == ESP_ERR_TIMEOUT && queued == before);
    assert(now_us - start >= 100'000 && now_us - start < 111'000);
    levels[CONFIG_IDF_TARGET_ESP32C6 ? 21 : 40] = 0;
}

void check_failure(Fault failure) {
    wio::Bus bus;
    assert(bus.open() == ESP_OK);
    const int before = queued;
    fault = failure;
    sx126x_chip_status_t status{};
    assert(sx126x_get_status(&bus, &status) != ok);
    const int expected = failure == Fault::descriptor ? ESP_ERR_INVALID_STATE : ESP_ERR_TIMEOUT;
    assert(bus.error() == expected);
    const auto* pending = last;
    fault = Fault::none;
    assert(sx126x_set_pkt_type(&bus, SX126X_PKT_TYPE_LORA) != ok);
    assert(sx126x_reset(&bus) != ok && bus.open() != ESP_OK);
    assert(bus.error() == expected && queued == before + 1 && last == pending);
    check_command({0xc0, 0});
}
}  // namespace

int main() {
    check_data();
    wio::Bus missing;
    assert(missing.open() == ESP_OK);
    const int before = queued;
    assert(sx126x_read_buffer(&missing, 7, nullptr, 1) != ok);
    assert(missing.error() == ESP_ERR_INVALID_ARG && queued == before);
    check_busy();
    check_failure(Fault::queue);
    check_failure(Fault::descriptor);
    check_failure(Fault::timeout);
    // A late completion can still read and write the abandoned buffers.
    check_command({0xc0, 0});
    std::memset(last->rx_buffer, 0x24, 2);
    std::puts(CONFIG_IDF_TARGET_ESP32C6 ? "C6 simulated SPI passed" : "S3 simulated SPI passed");
}
