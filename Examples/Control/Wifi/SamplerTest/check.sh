#!/bin/sh
set -eu
cd "$(dirname "$0")"
driver=${SCD4X_DIR:-../managed_components/jef-sure__scd4x}
if [ ! -f "$driver/src/scd4x.c" ] || [ ! -f "$driver/include/scd4x.h" ]; then
    echo "Build Control/Wifi or set SCD4X_DIR to jef-sure/scd4x 0.3.0 before this test." >&2
    exit 1
fi
build=$(mktemp -d "${TMPDIR:-/tmp}/esp-sampler.XXXXXXXX")
clean_sampler_test() {
    for file in "$build/"*.o "$build/check" "$build/nack"; do
        if [ -f "$file" ]; then unlink "$file"; fi
    done
    rmdir "$build"
}
trap clean_sampler_test EXIT
set -- -Wall -Wextra -Werror -O2 -IFakes -I../../../AirStation/DriverTest/Fakes -I"$driver/include"
if [ "${SANITIZE:-0}" = 1 ]; then
    set -- "$@" -fsanitize=address,undefined -fno-omit-frame-pointer
fi
"${CC:-cc}" -std=gnu23 "$@" -include Fakes/allocations.h -c "$driver/src/scd4x.c" -o "$build/driver.o"
set -- -std=c++26 "$@" -fno-exceptions -fno-rtti -I../main -I../../../components/air_reading/include
cxx=${CXX:-c++}
"$cxx" "$@" check.cpp Fakes/bus.cpp ../main/sample.cpp "$build/driver.o" -o "$build/check" -lm
"$build/check"

# The macOS linker lacks GNU --wrap. Rename the call sites for this build
# and reuse the same unmodified driver object in both test executables.
"$cxx" "$@" -Di2c_master_transmit=__real_i2c_master_transmit -c Fakes/bus.cpp -o "$build/bus.o"
"$cxx" "$@" -Dscd4x_read_measurement=__wrap_scd4x_read_measurement -Dscd4x_deinit=__wrap_scd4x_deinit \
    -c ../main/sample.cpp -o "$build/sample.o"
"$cxx" "$@" -D__real_scd4x_read_measurement=scd4x_read_measurement -D__real_scd4x_deinit=scd4x_deinit \
    -D__wrap_i2c_master_transmit=i2c_master_transmit check.cpp ../Recovery/nack.cpp \
    "$build/sample.o" "$build/bus.o" "$build/driver.o" -o "$build/nack" -lm
for scenario in occupied probe-timeout change-timeout recover; do
    "$build/nack" "$scenario"
done
echo "NACK fixture passed. Occupied address, probe timeout, address-change timeout and pending stop."
