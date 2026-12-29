// Invoke the handlers registered by web.cpp. Only dispatch, the socket, storage
// and board metrics are simulated. No live server or RFC 6455 parser runs here.
#include "archive.hpp"
#include "service.hpp"
#include "web.hpp"

#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <map>
#include <source_location>
#include <string>
#include <string_view>
#include <vector>

extern "C" const char dashboard[] asm("_binary_dashboard_start") = "<html>Room</html>";
room::archive::Stats room::archive::stats() { return {1, 2, 3, 4, 5, {"storage", 1, 2, 0}}; }

namespace {
using namespace std::literals;

struct Store final : room::Store {
    unsigned writes{};
    room::Lookup restore() override { return std::nullopt; }
    room::Save write(std::uint16_t) override { ++writes; return {}; }
};

std::map<std::string_view, httpd_uri_t> routes;
httpd_send_func_t writer{};
bool upgraded{}, fail_payload{};
std::string output;
std::string_view mime, input;
bool no_store{}, final_bit{};
int opcode{};
std::vector<int> sends;

void require(bool ok, std::source_location site = std::source_location::current()) {
    if (!ok) {
        std::fprintf(stderr, "web check failed line %u\n", site.line());
        std::exit(EXIT_FAILURE);
    }
}

std::string get(std::string_view path, std::string_view type) {
    const auto& uri = routes.at(path);
    httpd_req_t request{&routes, uri.user_ctx, HTTP_GET};
    no_store = false;
    mime = {};
    output.clear();
    require(uri.handler(&request) == ESP_OK && !writer && mime == type);
    require(no_store || path == "/ws");
    return output;
}

int frame(std::string_view data, int type = HTTPD_WS_TYPE_TEXT, bool final = true) {
    input = data;
    opcode = type;
    final_bit = final;
    sends.clear();
    output.clear();
    const auto& ws = routes.at("/ws");
    httpd_req_t request{&routes, ws.user_ctx, HTTP_GET};
    if (!upgraded) {
        // IDF 6.1.1 httpd_uri.c bypasses the GET handler on upgrade.
        upgraded = true;
        require(ws.ws_post_handshake_cb(&request) == ESP_OK && writer);
    }
    request.method = 0;
    const auto status = ws.handler(&request);
    if (status != ESP_OK) {
        upgraded = false;
        writer = nullptr;
    }
    return status;
}
}  // namespace

int httpd_start(httpd_handle_t* server, const httpd_config_t*) {
    *server = &routes;
    return ESP_OK;
}
int httpd_stop(httpd_handle_t) { routes.clear(); return ESP_OK; }
int httpd_register_uri_handler(httpd_handle_t server, const httpd_uri_t* uri) {
    require(server == &routes && uri->handler && uri->method == HTTP_GET);
    require(uri->is_websocket == (uri->uri == "/ws"sv));
    require(bool(uri->ws_post_handshake_cb) == uri->is_websocket);
    require(routes.emplace(uri->uri, *uri).second);
    return ESP_OK;
}
int httpd_resp_set_type(httpd_req_t*, const char* type) { mime = type; return ESP_OK; }
int httpd_resp_set_hdr(httpd_req_t*, const char* key, const char* value) {
    no_store = key == "Cache-Control"sv && value == "no-store"sv;
    return ESP_OK;
}
int httpd_resp_send(httpd_req_t*, const char* data, std::size_t n) {
    output.assign(data, n);
    return ESP_OK;
}
int httpd_resp_send_err(httpd_req_t*, int code, const char* reason) {
    require(code == HTTPD_400_BAD_REQUEST);
    output = reason;
    return ESP_OK;
}

int httpd_ws_get_fd_info(httpd_handle_t server, int fd) {
    require(server == &routes && fd == 7);
    return upgraded ? HTTPD_WS_CLIENT_WEBSOCKET : 1;
}
int httpd_sess_set_send_override(httpd_handle_t server, int fd, httpd_send_func_t fn) {
    require(server == &routes && fd == 7 && upgraded && !writer);
    writer = fn;
    return ESP_OK;
}
int httpd_ws_recv_frame(httpd_req_t*, httpd_ws_frame_t* frame, std::size_t capacity) {
    require(upgraded && writer && capacity == 125);
    if (input.size() > capacity) {
        return ESP_ERR_INVALID_SIZE;
    }
    frame->type = opcode;
    frame->final = final_bit;
    frame->len = input.size();
    std::memcpy(frame->payload, input.data(), input.size());
    return ESP_OK;
}
int httpd_ws_send_frame(httpd_req_t* request, httpd_ws_frame_t* frame) {
    // IDF 6.1.1 httpd_ws.c checks each return only for a negative result.
    require(frame->type == HTTPD_WS_TYPE_TEXT && writer);
    const auto fd = httpd_req_to_sockfd(request);
    const auto* body = reinterpret_cast<const char*>(frame->payload);
    if (writer(request->handle, fd, "hdr", 3, 0) < 0) {
        return ESP_FAIL;
    }
    return writer(request->handle, fd, body, frame->len, 0) < 0 ? ESP_FAIL : ESP_OK;
}
int send(int fd, const char* data, std::size_t n, int flags) {
    const auto retry = sends.size() % 2 != 0;
    require(fd == 7 && n && sends.size() < 4 && flags == (retry ? MSG_DONTWAIT : 0));
    int sent = retry ? int(n) : 1;
    if (fail_payload && sends.size() == 3) {
        sent = -1;
    }
    sends.push_back(sent);
    if (sent > 0) {
        output.append(data, sent);
    }
    return sent;
}

int main() {
    Store store;
    room::Service service{0xfedcba9876543210ull, store};
    require(room::start_web(service) == ESP_OK && routes.size() == 4);
    require(get("/", "text/html; charset=utf-8") == dashboard);
    require(get("/latest", "text/plain") == "EMPTY error=0");
    require(service.record(8200, 818, -1500, 41300).reading->sequence == 1);
    require(get("/latest", "text/plain") ==
            "SAMPLE boot=fedcba9876543210 seq=1 ppm=818 temp_mc=-1500 rh_milli=41300 age_ms=200 error=0");
    const auto api = get("/api", "application/json");
    require(api.contains(R"("ppm":818)") && api.contains(R"("result":"none")"));
    require(api.contains(R"("outbox":"storage","inbox_full":1,"flash_full":2,"unavailable":0)"));
    require(api.contains(R"("queued":1,"sent":2,"dropped":3,"failed":4,"retries":5)"));
    require(api.contains(R"("heap":60000,"min_heap":44000,"stack":1800,)"));
    require(get("/ws", {}) == "WebSocket required");

    require(frame("GET") == ESP_OK && output == "hdr" + api);
    require(sends == std::vector{1, 2, 1, int(api.size()) - 1});
    require(frame("GET", HTTPD_WS_TYPE_PONG) == ESP_OK && sends.empty());
    require(frame("GET\0"sv) == ESP_OK && output.contains(R"("result":"rejected")"));
    constexpr auto set = "SET fedcba9876543210 1 900";
    require(frame(set, HTTPD_WS_TYPE_BINARY) == ESP_FAIL && sends.empty());
    require(frame(set, HTTPD_WS_TYPE_TEXT, false) == ESP_FAIL && sends.empty());
    require(frame(std::string(126, 'x')) == ESP_ERR_INVALID_SIZE && sends.empty());
    require(store.writes == 0);

    fail_payload = true;
    require(frame(set) == ESP_FAIL && output == "hdr{");
    require(sends == std::vector{1, 2, 1, -1} && store.writes == 1);
    std::printf("SET reply payload writes [%d, %d] after one save.\n", sends[2], sends[3]);
    fail_payload = false;
    require(frame(set) == ESP_OK && output.contains(R"("result":"conflict")"));
    require(frame("SET fedcba9876543210 2 0") == ESP_OK && output.contains(R"("result":"saved")"));
    require(service.snapshot().limit == 0 && store.writes == 2);
    std::puts("RoomMonitor HTTP and WebSocket handlers passed.");
}
