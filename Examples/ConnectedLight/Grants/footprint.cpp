#include "grants.hpp"

// Object symbol sizes include padding on each target. Never linked into the LED app.
extern "C" {
unsigned char sign_bytes[sizeof(light::DeskSign)];
unsigned char panel_bytes[sizeof(grants::Panel)];
unsigned char command_result_bytes[sizeof(std::expected<void, grants::Failure>)];
}
