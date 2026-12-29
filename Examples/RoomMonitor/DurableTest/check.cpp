// Production worker, PUT and FlashRing on a single scripted task schedule.
#include "archive.hpp"
#include "flash_ring.hpp"
#include "model.hpp"

#include <algorithm>
#include <array>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <source_location>
#include <string>
#include <string_view>

extern "C" const char test_ca[] asm("_binary_test_ca_start") = "test CA";

struct Queue {
    std::byte slots[5][64];
    std::size_t bytes{};
    unsigned length{}, used{}, head{};
};
struct Client {
    std::string body, ack;
};

namespace {
namespace archive = room::archive;
using archive::Offer;
using namespace std::literals;
using offline::Sample;

std::string_view scenario = "", repair = "";
unsigned failures{}, change_at{};
constexpr auto old_boot = 0x1234567890abcdefULL;
constexpr auto new_boot = 0xfedcba9876543210ULL;
constexpr esp_partition_t partition{0x320000, 256 * 1024, 4096, false, false};
std::array<unsigned char, partition.size> flash;
bool missing{}, fail_read{};
unsigned fail_write{};
Queue inbox, outgoing;
Task upload{}, store{};
unsigned fail_create{}, dispatched{}, receipts{}, attempts{}, delays{};
bool receipt_waited{};
Client client;

void check(bool ok, std::source_location site = std::source_location::current()) {
    if (!ok) {
        std::fprintf(stderr, "Durable %.*s %.*s line %u, attempts %u, delays %u\n",
                     int(scenario.size()), scenario.data(), int(repair.size()), repair.data(),
                     site.line(), attempts, delays);
        std::exit(EXIT_FAILURE);
    }
}

Sample sample(unsigned n) {
    return {new_boot, 5000ULL * n, ROOM_DESTINATION, n, -1234, 65000, std::uint16_t(450 + n)};
}

Offer offer(unsigned n) {
    const auto s = sample(n);
    return archive::offer(s.boot, {s.sequence, s.time_ms, s.ppm, s.temp_mc, s.rh_milli});
}

void check_flash(unsigned count, Sample expected = {}) {
    offline::FlashRing reopened;
    check(reopened.open().has_value() && reopened.size() == count);
    const auto head = reopened.oldest();
    check(head && (count ? *head == expected : !*head));
}

Sample restored() {
    // Same sequence as the first new reading, different boot and payload.
    return {old_boot, 9900, ROOM_DESTINATION, 1, 20900, 41000, 560};
}

void startup() {
    missing = true;
    check(archive::start() == ESP_FAIL && offer(1) == Offer::unavailable);
    check(archive::stats().outbox.state == "storage"sv);
    missing = false;
    for (unsigned n = 1; n <= 4; ++n) {
        fail_create = n;
        check(archive::start() == ESP_ERR_NO_MEM);
        check(archive::stats().outbox.state == "unavailable"sv);
        check(!inbox.length && !outgoing.length && !upload && !store);
        check(offer(1) == Offer::unavailable);
    }
    check(archive::start() == ESP_OK && upload && store);
    check(archive::start() == ESP_ERR_INVALID_STATE);
}

void finish() {
    const auto stats = archive::stats();
    if (scenario == "full") {
        const auto capacity = offline::FlashRing{}.capacity();
        check(stats.outbox.inbox_full == 1 && stats.outbox.flash_full == 5 && !stats.outbox.unavailable);
        check(stats.dropped == 6 && !stats.failed && stats.queued == capacity && !stats.sent);
        check(dispatched == 1 && !attempts && offer(2) == Offer::queued);
        check_flash(capacity, sample(1));
    } else if (failures) {
        check(stats.outbox.state == "ready"sv && stats.queued == 0 && stats.sent == 1);
        check(dispatched == 1 && receipts == 1 && !stats.dropped);
        check(stats.failed == failures && stats.retries == failures && attempts == failures + 1);
        check(delays == (change_at ? change_at : failures * 120));
        check_flash(0);
    } else {
        check(stats.outbox.state == "ready"sv);
        check(scenario == "retry" && stats.queued == 0 && stats.sent == 6);
        check(!stats.dropped && stats.failed == 9 && stats.retries == 9);
        check(attempts == 15 && dispatched == 6 && receipts == 6 && delays == 12 && receipt_waited);
        check_flash(0);
    }
    std::exit(EXIT_SUCCESS);
}
}  // namespace

// The same bytes survive reopen. A fully programmed word may lose its return.
const esp_partition_t* esp_partition_find_first(int, int, const char*) {
    return missing ? nullptr : &partition;
}

int esp_partition_read(const esp_partition_t*, std::size_t pos, void* data, std::size_t len) {
    check(pos + len <= flash.size());
    if (fail_read) {
        fail_read = false;
        return ESP_FAIL;
    }
    std::memcpy(data, flash.data() + pos, len);
    return ESP_OK;
}

int esp_partition_write(const esp_partition_t*, std::size_t pos, const void* data, std::size_t len) {
    check(pos + len <= flash.size());
    for (std::size_t i = 0; i < len; ++i) {
        flash[pos + i] &= static_cast<const unsigned char*>(data)[i];
    }
    return fail_write && --fail_write == 0 ? ESP_FAIL : ESP_OK;
}

int esp_partition_erase_range(const esp_partition_t*, std::size_t pos, std::size_t len) {
    check(pos + len <= flash.size());
    std::memset(flash.data() + pos, 0xff, len);
    return ESP_OK;
}

QueueHandle_t xQueueCreate(unsigned length, std::size_t bytes) {
    if (fail_create && --fail_create == 0) {
        return nullptr;
    }
    auto& q = length == 1 ? outgoing : inbox;
    check((length == 1 || length == 5) && !q.length && bytes <= sizeof(q.slots[0]));
    q.bytes = bytes;
    q.length = length;
    return &q;
}

int xTaskCreate(Task task, const char*, unsigned, void*, unsigned, void* handle) {
    if (fail_create && --fail_create == 0) {
        return 0;
    }
    if (handle) {
        upload = task;
        *static_cast<TaskHandle_t*>(handle) = task;
    } else {
        store = task;
    }
    return pdPASS;
}

void vTaskDelete(TaskHandle_t task) {
    if (task) {
        check(task == upload);
        upload = nullptr;
    }
}

void vQueueDelete(QueueHandle_t q) {
    check(q && q->length && !upload);
    *q = {};
}

int xQueueSend(QueueHandle_t q, const void* data, unsigned wait) {
    if (q == &outgoing) {
        check(!wait && q->bytes == sizeof(Sample) && dispatched == archive::stats().sent);
        ++dispatched;
    } else if (wait) {
        check(wait == pdMS_TO_TICKS(100) && receipts + 1 == dispatched);
        check(archive::stats().sent == receipts);
        if (scenario == "retry" && !receipt_waited) {
            receipt_waited = true;
            return 0;  // One send timeout. The uploader must retain this receipt.
        }
        ++receipts;
    }
    if (q->used == q->length) {
        return 0;
    }
    std::memcpy(q->slots[(q->head + q->used) % q->length], data, q->bytes);
    ++q->used;
    return pdPASS;
}

int xQueueReceive(QueueHandle_t q, void* data, unsigned wait) {
    check(wait == portMAX_DELAY);
    if (!q->used) {
        if (q == &outgoing) {
            return 0;  // Yield the uploader after each receipt.
        }
        if (scenario == "full" || !outgoing.used) {
            finish();
        }
        upload(nullptr);  // Store has drained incoming readings. Run one head.
        // One measurement arrives during the first PUT, before its receipt.
        check(q->used == (scenario == "retry" && receipts == 1 ? 2u : 1u));
        check(archive::stats().sent + 1 == receipts);
    }
    std::memcpy(data, q->slots[q->head], q->bytes);
    q->head = (q->head + 1) % q->length;
    --q->used;
    return pdPASS;
}

// Initially no address, then a changing address, then offline. On the first
// head lose a reply, hold 503 through the delay cap, return a malformed ACK,
// then change generation as an otherwise good receipt arrives.
namespace {
std::uint32_t generation = 2;
}
std::uint32_t bench_wifi_generation() noexcept { return scenario == "retry" && delays == 1 ? 3 : generation; }
std::uint32_t bench_wifi_source() {
    if (scenario == "retry" && !delays) {
        return 0;
    }
    const bool changed_address = generation != 2 && (scenario == "retry" || repair == "route");
    return inet_addr(changed_address ? "192.0.2.2" : "192.0.2.1");
}
bool bench_wifi_online() noexcept { return scenario != "retry" || delays != 2; }

void vTaskDelay(unsigned ticks) {
    simulated_us += ticks * 10'000;  // 100 Hz fake tick.
    const auto stats = archive::stats();
    const std::string_view state = stats.outbox.state;
    if (failures) {
        check(ticks == pdMS_TO_TICKS(500) && state == scenario && !stats.sent && !receipts);
        check(stats.queued == 1 && stats.failed == attempts && attempts <= failures);
        check(attempts == 1 + delays / 120 && (!change_at || delays < change_at));
        if (delays % 120 == 0) {
            simulated_us += 10'000;  // One late wake distinguishes measured from nominal waits.
            check_flash(1, sample(1));
        }
        if (++delays == change_at) {
            generation += 2;
        }
        return;
    }
    check(state == (delays == 0 ? "no_source" : delays < 3 ? "offline" :
                    attempts == 1 ? "transport" : attempts <= 7 ? "busy" : "bad_reply"));
    constexpr unsigned ms[]{250, 250, 250, 500, 1000, 2000, 4000, 8000, 15000, 15000, 500, 500};
    check(scenario == "retry" && delays < std::size(ms) && ticks == pdMS_TO_TICKS(ms[delays]));
    check(attempts == (delays < 3 ? 0 : std::min(delays - 2, 8u)));
    if (++delays == std::size(ms)) {
        generation += 2;
    }
}

Client* esp_http_client_init(const esp_http_client_config_t* cfg) {
    const bool retry = scenario == "retry";
    const auto head = retry ? (receipts ? sample(receipts) : restored()) : sample(1);
    const auto depth = receipts ? 6 - receipts : 5;
    check_flash(retry ? depth : 1, head);
    ++attempts;
    check(attempts <= (retry ? 15u : failures + 1));
    if (failures && attempts > 1) {
        check(archive::stats().outbox.state == scenario);
        check(delays == (change_at ? change_at : (attempts - 1) * 120));
    }
    if (retry && attempts <= 10) {
        constexpr std::string_view states[]{"offline", "transport", "busy", "busy", "busy",
                                            "busy", "busy", "busy", "bad_reply", "retired"};
        check(archive::stats().outbox.state == states[attempts - 1]);
    }
    check(!retry || delays >= 3);
    const auto boot = head.boot == old_boot ? "1234567890abcdef"s : "fedcba9876543210"s;
    const auto seq = std::to_string(head.sequence);
    check(cfg->transport_type == HTTP_TRANSPORT_OVER_SSL && cfg->method == HTTP_METHOD_PUT);
    check(cfg->disable_auto_redirect && cfg->port == 8443);
    const bool rerouted = retry ? attempts > 8 : repair == "route" && attempts > 1;
    check(cfg->host == (rerouted ? "192.0.2.2"sv : "192.0.2.1"sv));
    check(cfg->common_name == "telemetry.test"sv && cfg->cert_pem == test_ca);
    check(cfg->path == "/samples/" + boot + "/" + seq);
    client.body = std::to_string(head.time_ms) + " " + std::to_string(head.ppm) + " "
                + std::to_string(head.temp_mc) + " " + std::to_string(head.rh_milli) + "\n";
    client.ack = "ACK " + boot + " " + seq + "\n";
    return scenario == "setup" && attempts <= failures ? nullptr : &client;
}

int esp_http_client_set_header(Client*, const char*, const char*) { return ESP_OK; }
int esp_http_client_open(Client*, int) {
    return scenario == "certificate" && attempts <= failures ? ESP_FAIL : ESP_OK;
}
void esp_http_client_get_and_clear_last_tls_error(Client*, int*, int* flags) {
    check(scenario == "certificate" && attempts <= failures);
    *flags = 1;
}
int esp_http_client_write(Client* c, const char* data, int length) {
    check(scenario != "certificate" || attempts > failures);
    check(c->body == std::string_view(data, std::size_t(length)));
    c->body.clear();
    return length;
}
std::int64_t esp_http_client_fetch_headers(Client* c) {
    check(c->body.empty());
    if (scenario == "retry" && attempts == 1) {
        check(offer(5) == Offer::queued && archive::stats().queued == 6);
        return -1;
    }
    return std::int64_t(c->ack.size());
}
int esp_http_client_get_status_code(Client*) {
    if (scenario == "refused" && attempts <= failures) {
        return repair == "same" ? 500 : 409;
    }
    return scenario == "retry" && attempts >= 2 && attempts <= 7 ? 503 : 200;
}
bool esp_http_client_is_chunked_response(Client*) { return false; }
int esp_http_client_read_response(Client* c, char* body, int size) {
    check(size == int(c->ack.size()));
    std::memcpy(body, c->ack.data(), c->ack.size());
    if (attempts == 8 || (scenario == "bad_reply" && attempts <= failures)) {
        body[size - 2] = '2';
    }
    if (attempts == 9) {
        generation += 2;
    }
    return size;
}
bool esp_http_client_is_complete_data_received(Client*) { return true; }
void esp_http_client_cleanup(Client*) {
    if (failures && attempts > 1) {
        check(archive::stats().outbox.state == scenario);  // Still awaiting the PUT result.
    }
}

int main(int argc, char** argv) {
    check(argc == 2 || argc == 3);
    scenario = argv[1];
    if (argc == 3) {
        repair = argv[2];
        failures = repair == "prolonged" ? 3 : 1;
        if (repair == "route" || repair == "link") {
            change_at = 4;
        } else if (repair == "boundary") {
            change_at = 120;
        }
    }
    flash.fill(0xff);
    if (scenario == "startup") {
        startup();
        return 0;
    }

    offline::FlashRing seed;
    check(seed.open().has_value());
    auto old = restored();
    if (scenario == "foreign" || scenario == "read-error" || scenario == "retry") {
        if (scenario == "foreign") {
            ++old.destination;
        }
        check(seed.append(old).has_value());
    } else if (scenario == "full") {
        for (unsigned i = 1; i <= seed.capacity(); ++i) {
            check(seed.append(sample(i)).has_value());
        }
    }
    check(archive::start() == ESP_OK && upload && store);
    if (scenario == "retry") {
        for (unsigned i = 1; i <= 4; ++i) {
            check(offer(i) == Offer::queued);
        }
        check(archive::stats().queued == 5);
        check_flash(1, old);  // Only the restored head is durable so far.
    } else if (scenario == "full") {
        for (unsigned i = 1; i <= 5; ++i) {
            check(offer(seed.capacity() + i) == Offer::queued);
        }
        check(offer(seed.capacity() + 6) == Offer::full && archive::stats().queued == seed.capacity() + 5);
    } else if (failures) {
        check(offer(1) == Offer::queued);
    } else if (scenario == "read-error") {
        fail_read = true;
    } else if (scenario != "foreign") {
        check(offer(1) == Offer::queued);
        // The first two writes are payload and commit. The next two mark
        // retirement after the receiver confirms the exact sample.
        fail_write = scenario == "append-error" ? 2 : scenario == "ack-intent" ? 3 : 4;
    }
    store(nullptr);  // Clean drain and capacity checks end in finish().

    check(offer(2) == Offer::unavailable);
    const auto stats = archive::stats();
    check(stats.outbox.state == (scenario == "foreign" ? "destination"sv : "storage"sv));
    check(stats.outbox.unavailable == 1 && !stats.outbox.inbox_full && !stats.outbox.flash_full);
    check(!fail_read && !fail_write && stats.failed == 1 && !stats.sent && stats.dropped == 1);
    if (scenario == "foreign" || scenario == "read-error") {
        check(!attempts && !dispatched);
        check_flash(1, old);
    } else if (scenario == "append-error") {
        check(!attempts && !dispatched);
        check_flash(1, sample(1));
    } else {
        check(scenario == "ack-intent" || scenario == "ack-latch");
        check(attempts == 1 && receipts == 1);
        check_flash(scenario == "ack-intent" ? 1 : 0, sample(1));
    }
}
