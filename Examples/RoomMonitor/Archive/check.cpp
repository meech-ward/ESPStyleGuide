// Run the firmware worker synchronously. Inject arrivals, failures and destination
// changes at the blocking calls. test_server.py covers real TLS and SQLite.
#include "archive.hpp"
#include "model.hpp"

#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <iterator>
#include <source_location>
#include <string>
#include <string_view>

extern "C" const char test_ca[] asm("_binary_test_ca_start") = "bench CA";

struct Queue {
    std::byte slots[4][64];
    std::size_t bytes{};
    unsigned head{}, used{};
};
struct Client {
    std::string body, ack;
    bool wrote{};
};

namespace {
using namespace std::literals;
namespace archive = room::archive;
constexpr std::uint64_t boot = 0xfedcba9876543210ull;
Queue queue;
Task worker{};
Client client;
bool task_available{}, deleted{}, changing{};
std::uint32_t ip{}, generation{};
unsigned calls{}, delays{};

enum class Effect { ok, lost, busy, wrong, chunked, change, late, cancel, certificate, conflict, short_read };
struct Attempt {
    unsigned sequence;
    Effect effect;
};
constexpr Attempt script[] = {
#ifdef ROOM_RETRY_TRACE
    // Same arrivals and HTTP outcomes. Lose a reply and receive a 503
    // both with backlog (1, 2) and without (6, 8).
#ifdef ROOM_RETRY_IF_EMPTY
    {1, Effect::lost}, {2, Effect::busy},
#else
    {1, Effect::lost}, {1, Effect::ok}, {2, Effect::busy}, {2, Effect::ok},
#endif
    {3, Effect::ok}, {4, Effect::ok}, {6, Effect::lost}, {6, Effect::ok},
    {8, Effect::busy}, {8, Effect::ok}, {9, Effect::ok}
#else
    {1, Effect::lost}, {1, Effect::ok}, {2, Effect::busy}, {2, Effect::busy},
    {3, Effect::wrong}, {4, Effect::chunked}, {6, Effect::ok},
    {8, Effect::change}, {10, Effect::late}, {11, Effect::cancel},
    {12, Effect::certificate}, {13, Effect::conflict}, {14, Effect::busy}, {14, Effect::ok},
    {15, Effect::short_read}, {15, Effect::ok}, {UINT32_MAX, Effect::ok}
#endif
};

void require(bool ok, std::source_location site = std::source_location::current()) {
    if (!ok) {
        std::fprintf(stderr, "archive check failed line %u after %u requests\n", site.line(), calls);
        std::exit(EXIT_FAILURE);
    }
}

using archive::Offer;

void send_sample(unsigned sequence, Offer expected = Offer::queued) {
    require(archive::offer(boot, {sequence, 5000, 850, -1234, 65000}) == expected);
}

void counters(unsigned queued, unsigned sent, unsigned failed, unsigned dropped, unsigned retries) {
    const auto s = archive::stats();
    require(s.queued == queued && s.sent == sent && s.failed == failed);
    require(s.dropped == dropped && s.retries == retries);
}

#ifdef ROOM_RETRY_TRACE
void next_batch() {
    if (calls == std::size(script) - 3) {
        send_sample(8);
        return;
    }
    require(calls == std::size(script));
#ifdef ROOM_RETRY_IF_EMPTY
    counters(0, 5, 2, 6, 2);
    require(delays == 2);
#else
    counters(0, 7, 0, 6, 4);
    require(delays == 4);
#endif
    std::exit(EXIT_SUCCESS);
}
#else
void next_batch() {
    switch (calls) {
    case 7:
        counters(0, 2, 3, 6, 2);
        send_sample(8);  // Retired during TLS. Its body never leaves.
        send_sample(9);  // Retired while waiting. No request.
        break;
    case 8:
        counters(0, 2, 5, 6, 2);
        send_sample(10);  // An ACK arrives after a disconnect.
        break;
    case 9:
        counters(0, 2, 6, 6, 2);
        send_sample(11);  // Another disconnect cancels the retry.
        break;
    case 10:
        counters(0, 2, 7, 6, 2);
        for (auto seq : {12u, 13u, 14u, 15u}) {
            send_sample(seq);
        }
        break;
    case 16:
        counters(0, 4, 9, 6, 4);
        require(archive::offer(boot, {UINT32_MAX, INT64_MAX, 65535, 130000, 100000}) == Offer::queued);
        break;
    case std::size(script):
        counters(0, 5, 9, 6, 4);
        require(delays == 5);
        std::puts("Archive worker passed. 20 offers, 17 attempts, 5 receipts, 9 failed, 6 dropped.");
        std::exit(EXIT_SUCCESS);
    default:
        require(false);
    }
}
#endif

Effect effect() { return script[calls].effect; }
}  // namespace

std::uint32_t bench_wifi_source() {
    if (changing) {
        generation += 2;
    }
    return ip;
}
std::uint32_t bench_wifi_generation() noexcept { return generation; }

QueueHandle_t xQueueCreate(unsigned length, std::size_t bytes) {
    require(length == std::size(queue.slots) && bytes <= sizeof(queue.slots[0]));
    queue.bytes = bytes;
    return &queue;
}
unsigned uxQueueMessagesWaiting(QueueHandle_t q) {
    require(q == &queue);
    return q->used;
}
void vQueueDelete(QueueHandle_t q) {
    require(q == &queue);
    deleted = true;
}
int xQueueSend(QueueHandle_t q, const void* item, unsigned wait) {
    require(q == &queue && wait == 0);
    if (q->used == std::size(q->slots)) {
        return 0;
    }
    std::memcpy(q->slots[(q->head + q->used) % 4], item, q->bytes);
    ++q->used;
    return pdPASS;
}
int xQueueReceive(QueueHandle_t q, void* item, unsigned wait) {
    require(q == &queue && wait == portMAX_DELAY);
    if (!q->used) {
        next_batch();
    }
    require(q->used);
    std::memcpy(item, q->slots[q->head], q->bytes);
    q->head = (q->head + 1) % 4;
    --q->used;
    return pdPASS;
}
int xTaskCreate(Task task, const char*, unsigned, void*, unsigned, void*) {
    if (!task_available) {
        return 0;
    }
    worker = task;
    return pdPASS;
}
void vTaskDelay(unsigned ticks) {
    require(ticks == 25 && calls);
    ++delays;
#ifdef ROOM_RETRY_TRACE
    if (script[calls - 1].sequence == 8) {
        send_sample(9);  // Arrival after the decision cannot cancel the retry.
    }
    simulated_us += 250'000;
#endif
    if (script[calls - 1].effect == Effect::cancel) {
        generation += 2;
    }
}

Client* esp_http_client_init(const esp_http_client_config_t* config) {
    require(calls < std::size(script));
    require(config->common_name == "telemetry.test"sv && config->cert_pem == test_ca);
    require(config->method == HTTP_METHOD_PUT && config->transport_type == HTTP_TRANSPORT_OVER_SSL);
    require(config->port == 8443 && config->disable_auto_redirect && config->timeout_ms == 3000);
    require(config->host == (ip == inet_addr("192.0.2.1") ? "192.0.2.1"sv : "192.0.2.2"sv));
    const auto seq = std::to_string(script[calls].sequence);
    require(config->path == "/samples/fedcba9876543210/" + seq);
    client.body = script[calls].sequence == UINT32_MAX
        ? "9223372036854775807 65535 130000 100000\n" : "5000 850 -1234 65000\n";
    client.ack = "ACK fedcba9876543210 " + seq + "\n";
    client.wrote = false;
    return &client;
}
int esp_http_client_set_header(Client*, const char* key, const char* value) {
    require(key == "Content-Type"sv && value == "text/plain"sv);
    return ESP_OK;
}
int esp_http_client_open(Client* c, int length) {
    require(length == int(c->body.size()));
    if (calls == 0) {
        send_sample(6);  // Four queued plus the in-flight reading.
        send_sample(7, Offer::full);
        counters(5, 0, 0, 6, 0);
    }
    if (effect() == Effect::change) {
        ip = inet_addr("192.0.2.2");
        generation += 2;
    }
    return effect() == Effect::certificate ? -1 : ESP_OK;
}
void esp_http_client_get_and_clear_last_tls_error(Client*, int* tls, int* flags) {
    *tls = -MBEDTLS_ERR_X509_CERT_VERIFY_FAILED;
    *flags = 0;
}
int esp_http_client_write(Client* c, const char* body, int length) {
    require(!c->wrote && c->body == std::string_view(body, std::size_t(length)));
    c->wrote = true;
    return length;
}
std::int64_t esp_http_client_fetch_headers(Client* c) {
    return effect() == Effect::lost ? -1 : std::int64_t(c->ack.size());
}
int esp_http_client_get_status_code(Client*) {
    if (effect() == Effect::busy || effect() == Effect::cancel) {
        return 503;
    }
    return effect() == Effect::conflict ? 409 : 200;
}
bool esp_http_client_is_chunked_response(Client*) { return effect() == Effect::chunked; }
int esp_http_client_read_response(Client* c, char* body, int length) {
    require(length == int(c->ack.size()));
    std::memcpy(body, c->ack.data(), c->ack.size());
    if (effect() == Effect::wrong) {
        body[length - 2] = '9';  // Valid ACK for another reading.
    }
    if (effect() == Effect::late) {
        generation += 2;
    }
    return effect() == Effect::short_read ? length - 1 : length;
}
bool esp_http_client_is_complete_data_received(Client*) { return true; }
void esp_http_client_cleanup(Client* c) {
    require(c->wrote == (effect() != Effect::change && effect() != Effect::certificate));
#ifdef ROOM_RETRY_TRACE
    simulated_us += effect() == Effect::ok ? 200 : 100;
#endif
    ++calls;
}

int main() {
    require(archive::start() == ESP_ERR_NO_MEM && deleted);
    ip = inet_addr("192.0.2.1");
    send_sample(99, Offer::unavailable);  // No worker.
    task_available = true;
    require(archive::start() == ESP_OK && worker);
    require(archive::start() == ESP_ERR_INVALID_STATE);
    ip = 0;
    send_sample(99, Offer::no_source);  // No destination.
    ip = inet_addr("192.0.2.1");
    generation = 1;
    send_sample(99, Offer::changed);  // SOURCE is being replaced.
    generation = 2;
    changing = true;
    send_sample(99, Offer::changed);  // SOURCE changed during the read.
    changing = false;
    for (auto seq : {1u, 2u, 3u, 4u, 5u}) {
        send_sample(seq, seq == 5 ? Offer::full : Offer::queued);
    }
    counters(4, 0, 0, 5, 0);
    worker(nullptr);
    return EXIT_FAILURE;
}
