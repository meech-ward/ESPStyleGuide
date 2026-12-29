#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
trial=$(mktemp -d "${TMPDIR:-/tmp}/latest.XXXXXXXX")
trap 'rm -rf "$trial"' EXIT

flags=(-std=c++26 -O2 -DNDEBUG -fno-rtti -fno-exceptions -Wall -Wextra -Werror)
if [[ ${SANITIZE:-0} == 1 ]]; then
    flags+=(-fsanitize=address,undefined -fno-omit-frame-pointer -fno-sanitize-recover=all)
fi
build() {
    "${CXX:-c++}" "${flags[@]}" "$1" -o "$trial/check"
}
build latest.cpp
"$trial/check"

# Each control must build and fail for the intended reason.
reject_change() {
    sed "$1" latest.cpp > "$trial/control.cpp"
    build "$trial/control.cpp"
    if "$trial/check" > "$trial/log" 2>&1; then
        echo "Control escaped the test for $2" >&2
        exit 1
    fi
    grep -Fxq "$2" "$trial/log" || { cat "$trial/log"; exit 1; }
    echo "Rejected control ($2)"
}
reject_change 's/due_ = std::min(expires_, now + delay_);/phase_ = Phase::current;/' 'lost the retry'
reject_change 's/frame.snapshot.revision == latest_.revision/true/' 'lost an edit during the send'
reject_change 's/now >= expires_/now > expires_/' 'posted at expiry'
reject_change 's/ || frame.session != session_//' 'old failure closed new reader'
