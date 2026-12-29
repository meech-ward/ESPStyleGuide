// Compile only with an IDF component that requires nvs_flash and esp_timer.
#include <esp_timer.h>
#include <nvs_handle.hpp>

#include <concepts>
#include <cstdint>
#include <memory>
#include <utility>

#ifdef __cpp_exceptions
#error "This probe checks the exceptions-disabled configuration."
#endif

enum class Mode : std::int8_t { automatic = -1 };
static_assert(nvs::itemTypeOf(64) == nvs::ItemType::I32);
static_assert(nvs::itemTypeOf(std::uint8_t{64}) == nvs::ItemType::U8);
static_assert(nvs::itemTypeOf(Mode::automatic) == nvs::ItemType::U8);
static_assert(nvs::itemTypeOf(std::to_underlying(Mode::automatic)) == nvs::ItemType::I8);

static_assert(requires(esp_err_t err, nvs::NVSHandle& h, std::uint8_t value,
                       nvs_type_t type, esp_timer_handle_t timer) {
    { nvs::open_nvs_handle("display", NVS_READONLY, &err) }
        -> std::same_as<std::unique_ptr<nvs::NVSHandle>>;
    { h.get_item("brightness", value) } -> std::same_as<esp_err_t>;
    { h.find_key("brightness", type) } -> std::same_as<esp_err_t>;
    { h.commit() } -> std::same_as<esp_err_t>;
    { esp_timer_stop_blocking(timer, 10) } -> std::same_as<esp_err_t>;
});
