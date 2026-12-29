#pragma once

#include "../../Control/Wifi/main/commands.hpp"

namespace light {
// The sign peer can queue work across reconnects. Require it to echo
// the connection number it obtained with SESSION on this boot.
[[nodiscard]] inline std::expected<control::Request, std::string_view>
parse_sign(std::string_view args, unsigned session) {
    const auto space = args.find(' ');
    unsigned requested{};
    if (space == args.npos || !control::integer(args.substr(0, space), requested)) {
        return std::unexpected("FORMAT");
    }
    if (!requested || requested != session) {
        return std::unexpected("STALE");
    }
    const auto request = control::parse_request(args.substr(space + 1));
    if (!request) {
        return std::unexpected("FORMAT");
    }
    return *request;
}
}  // namespace light
