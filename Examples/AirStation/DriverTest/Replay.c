#include "scd4x.h"

#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define CHECK(test) do { \
    if (!(test)) { \
        fprintf(stderr, "SCD4x replay failed at line %d: %s\n", __LINE__, #test); \
        exit(EXIT_FAILURE); \
    } \
} while (0)

// Sensirion SCD4x datasheet v1.7, table 11. Corrupt one CRC at a time.
static uint8_t sample[] = {0x01, 0xf4, 0x33, 0x66, 0x67, 0xa2, 0x5e, 0xb9, 0x3c};
static const uint8_t scd41[] = {0x14, 0x40, 0x51};
static const uint8_t busy[] = {0x80, 0x00, 0xa2};
static const uint8_t ready[] = {0x80, 0x01, 0x93};

static const struct {
    uint16_t command;
    const uint8_t *response;
    size_t length;
} steps[] = {
    {0x3f86, NULL, 0}, {0x202f, scd41, sizeof scd41}, {0x21b1, NULL, 0},
    {0xe4b8, busy, sizeof busy},
    {0xe4b8, ready, sizeof ready}, {0xec05, sample, sizeof sample},
    {0xe4b8, ready, sizeof ready}, {0xec05, sample, sizeof sample},
    {0xe4b8, ready, sizeof ready}, {0xec05, sample, sizeof sample},
    {0xe4b8, ready, sizeof ready}, {0xec05, sample, sizeof sample},
    {0x3f86, NULL, 0},
};

static struct i2c_master_dev_t {
    size_t next;
    bool awaiting_read;
} bus;

esp_err_t i2c_master_transmit(i2c_master_dev_handle_t dev, const uint8_t *data,
                              size_t size, int timeout_ms) {
    CHECK(dev == &bus && !bus.awaiting_read && timeout_ms > 0);
    CHECK(bus.next < sizeof steps / sizeof steps[0]);
    CHECK(size == 2 && ((data[0] << 8) | data[1]) == steps[bus.next].command);
    bus.awaiting_read = steps[bus.next].response != NULL;
    if (!bus.awaiting_read) {
        ++bus.next;
    }
    return ESP_OK;
}

esp_err_t i2c_master_receive(i2c_master_dev_handle_t dev, uint8_t *data,
                             size_t size, int timeout_ms) {
    CHECK(dev == &bus && bus.awaiting_read && timeout_ms > 0);
    CHECK(size == steps[bus.next].length);
    memcpy(data, steps[bus.next].response, size);
    bus.awaiting_read = false;
    ++bus.next;
    return ESP_OK;
}

int main(void) {
    scd4x_t *sensor = scd4x_init(&bus);
    CHECK(sensor && sensor->variant == SCD4X_VARIANT_SCD41);
    CHECK(scd4x_start_periodic_measurement(sensor) == ESP_OK);

    scd4x_measurement_t result = {.co2 = 432, .temperature = 23, .humidity = 50};
    CHECK(scd4x_read_measurement(sensor, &result) == ESP_ERR_NOT_FINISHED);
    CHECK(result.co2 == 432 && result.temperature == 23 && result.humidity == 50);
    for (size_t crc = 2; crc < sizeof sample; crc += 3) {
        sample[crc] ^= 1;
        CHECK(scd4x_read_measurement(sensor, &result) == ESP_ERR_INVALID_CRC);
        CHECK(result.co2 == 432 && result.temperature == 23 && result.humidity == 50);
        sample[crc] ^= 1;
    }
    CHECK(scd4x_read_measurement(sensor, &result) == ESP_OK);
    CHECK(result.co2 == 500);
    CHECK(fabsf(result.temperature - 25.00267f) < 0.00001f);
    CHECK(fabsf(result.humidity - 37.00160f) < 0.00001f);
    CHECK(scd4x_deinit(&sensor) == ESP_OK && sensor == NULL);
    CHECK(bus.next == sizeof steps / sizeof steps[0]);

    printf("SCD4x host replay passed (busy, 3 CRC errors, %.0f ppm, %.3f C, %.3f %%RH).\n",
           result.co2, result.temperature, result.humidity);
}
