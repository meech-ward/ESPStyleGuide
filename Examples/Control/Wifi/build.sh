#!/usr/bin/env bash
set -eu
cd "$(dirname "$0")"
defaults="$PWD/sdkconfig.defaults"
target=esp32c6
suffix=
case "${1:-generated}" in
    generated) ;;
    sensor)
        suffix=-sensor
        defaults="$defaults;$PWD/sensor.defaults"
        ;;
    coexist)
        suffix=-coexist
        defaults="$defaults;$PWD/sensor.defaults;$PWD/coexist.defaults"
        ;;
    coexist-faults)
        suffix=-coexist-faults
        defaults="$defaults;$PWD/sensor.defaults;$PWD/coexist.defaults;$PWD/watch.defaults;$PWD/faults.defaults"
        ;;
    coexist-nack)
        suffix=-coexist-nack
        defaults="$defaults;$PWD/sensor.defaults;$PWD/coexist.defaults;$PWD/watch.defaults;$PWD/nack.defaults"
        ;;
    coexist-watch)
        suffix=-coexist-watch
        defaults="$defaults;$PWD/sensor.defaults;$PWD/coexist.defaults;$PWD/watch.defaults"
        ;;
    plus) target=esp32s3 ;;
    plus-burst)
        target=esp32s3
        suffix=-burst
        defaults="$defaults;$PWD/burst.defaults"
        ;;
    *) echo "Usage: ./build.sh [generated|sensor|coexist|coexist-watch|coexist-faults|coexist-nack|plus|plus-burst]" >&2; exit 2 ;;
esac
build="$PWD/.build/$target$suffix"
python3 ../../../tools/sdk.py "$target" "$build"
idf.py -B "$build" -DIDF_TARGET="$target" -DSDKCONFIG="$build/sdkconfig" \
    -DSDKCONFIG_DEFAULTS="$defaults" reconfigure
cmake --build "$build" --parallel 5
python3 ../../../tools/sdk.py flags "$build"
