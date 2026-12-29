#pragma once

#include "../../control.hpp"
#include <charconv>
#include <optional>
#include <string_view>

namespace control {

template<typename Integer>
[[nodiscard]] bool integer(std::string_view token, Integer& result) {
    if (token.empty()) {
        return false;
    }
    const auto end = token.data() + token.size();
    const auto [next, error] = std::from_chars(token.data(), end, result);
    return error == std::errc{} && next == end;
}

[[nodiscard]] inline std::optional<Request> parse_request(std::string_view args) {
    const auto space = args.find(' ');
    Request command{};
    if (space == args.npos || !integer(args.substr(0, space), command.sequence) ||
        !integer(args.substr(space + 1), command.percent)) {
        return {};
    }
    return command;
}

}  // namespace control
