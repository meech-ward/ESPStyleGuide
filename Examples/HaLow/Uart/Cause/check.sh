#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p .build
work=$(mktemp -d .build/cause.XXXXXX)
trap 'rm -rf -- "$work"' EXIT
cp -R ../main "$work/main"
patch -s -F0 -d "$work" -p0 < cause.patch
sed 's/pdMS_TO_TICKS(40)/pdMS_TO_TICKS(120)/g' "$work/main/exchange.cpp" > "$work/main/slower.cpp"

flags=(-std=c++26 -O2 -Wall -Wextra -Werror -DNDEBUG -fno-exceptions -fno-rtti -I../simulation -I../main)
if [[ ${SANITIZE:-0} == 1 ]]; then
    flags+=(-fsanitize=address,undefined -fno-sanitize-recover=all -fno-omit-frame-pointer)
fi
build() {
    "${CXX:-c++}" "${flags[@]}" "$@"
}
build -c ../simulation/exchange_test.cpp -o "$work/existing.o"
build -c probe.cpp -o "$work/probe.o"
for variant in baseline diagnostic slower; do
    case $variant in
        baseline) src=../main/exchange.cpp ;;
        diagnostic) src=$work/main/exchange.cpp ;;
        slower) src=$work/main/slower.cpp ;;
    esac
    build -c "$src" -o "$work/exchange.o"
    for suite in probe existing; do
        # The existing simulation requires exact 40 ms turns.
        if [[ $variant == slower && $suite == existing ]]; then continue; fi
        build "$work/exchange.o" "$work/$suite.o" -o "$work/test"
        "$work/test" > "$work/$suite.$variant.txt"
    done
done
python3 -B test_probe.py "$work"
python3 -B recorded.py
