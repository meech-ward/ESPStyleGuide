#include <cstdint>
#include <cstdio>
#include <expected>
#include <optional>

namespace {

using Brightness = std::uint8_t;
constexpr Brightness default_brightness = 64;

enum class Status { ok, key_missing, read_failed };

// Stand-in for an NVS read. Only a successful read writes the output.
struct FakeNvs {
    Status status;
    Brightness stored = 0;

    [[nodiscard]] Status read_brightness(Brightness* out) const {
        if (status == Status::ok) {
            *out = stored;
        }
        return status;
    }
};

struct Led {
    Brightness brightness;
};

[[nodiscard]] Status restore_with_status(const FakeNvs& nvs, Led& led) {
    Brightness saved{};
    const auto status = nvs.read_brightness(&saved);
    if (status == Status::key_missing) {
        led.brightness = default_brightness;
        return Status::ok;
    }
    if (status != Status::ok) {
        return status;
    }
    led.brightness = saved;
    return Status::ok;
}

[[nodiscard]] std::expected<std::optional<Brightness>, Status>
lookup_brightness(const FakeNvs& nvs) {
    Brightness saved{};
    const auto status = nvs.read_brightness(&saved);
    if (status == Status::key_missing) {
        return std::nullopt;
    }
    if (status != Status::ok) {
        return std::unexpected(status);
    }
    return saved;
}

[[nodiscard]] Status restore_with_expected(const FakeNvs& nvs, Led& led) {
    const auto saved = lookup_brightness(nvs);
    if (!saved) {
        return saved.error();
    }
    led.brightness = saved->value_or(default_brightness);
    return Status::ok;
}

}  // namespace

int main() {
    constexpr Brightness initial = 25;
    constexpr struct {
        FakeNvs nvs;
        Status status;
        Brightness brightness;
    } cases[] = {
        {{Status::read_failed}, Status::read_failed, initial},
        {{Status::key_missing}, Status::ok, default_brightness},
        {{Status::ok, 0}, Status::ok, 0},
        {{Status::ok, 90}, Status::ok, 90},
    };

    for (const auto& test : cases) {
        Led direct{initial};
        Led wrapped{initial};
        if (restore_with_status(test.nvs, direct) != test.status ||
            direct.brightness != test.brightness) {
            std::puts("Status check failed");
            return 1;
        }
        if (restore_with_expected(test.nvs, wrapped) != test.status ||
            wrapped.brightness != test.brightness) {
            std::puts("Expected check failed");
            return 1;
        }
    }
    std::puts("Both callers passed all four brightness checks.");
}
