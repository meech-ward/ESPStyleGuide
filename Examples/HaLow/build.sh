#!/usr/bin/env bash
# Offline only. Use a fresh source tree and keep each build beside its configuration.
set -euo pipefail
cd "$(dirname "$0")"
kit=$PWD
role=${1:-porting_assistant}
flash=${2:-8}
country=${3:-US}
transport=${4:-udp}
if (( $# > 4 )) || [[ $# -gt 2 && $role != link ]] || [[ $country != US && $country != CA ]] ||
    [[ $transport != udp && $transport != tcp && $transport != delivery && $transport != delivery-8s && $transport != media ]]; then
    echo "Use link 8|16 [US|CA [udp|tcp|delivery|delivery-8s|media]]." >&2
    exit 2
fi
if [[ $transport == delivery-8s && $flash != 8 ]]; then
    echo "The 8 s scan experiment applies only to the 8 MB station." >&2
    exit 2
fi
case "$role:$flash" in
    porting_assistant:8|porting_assistant:16|link:8|link:16|ap_mode:vendor|sta_connect:vendor) ;;
    *) echo "Use porting_assistant 8|16, link 8|16 [US|CA [udp|tcp|delivery|delivery-8s|media]], ap_mode vendor or sta_connect vendor." >&2; exit 2 ;;
esac
[[ "$(idf.py --version)" == "ESP-IDF v6.1.1" ]] || { echo 'Activate ESP-IDF 6.1.1 first.' >&2; exit 1; }

cache=$(cd "${HALOW_CACHE:-../../work/halow-check}" && pwd)
(cd "$cache" && shasum -a 256 -c - <<'SUMS'
4ac551dd353aa5cd0d8736ac5266c1d1beed301c5e6cb4f603a7e805ee90f174  source.tgz
1d4008aa9fd0f1f08b30c7ea20baf0af0508fb1350df7372b2247900be1cc1de  mm-iot-sdk.tgz
b78b75f20ff619b81eb7823aa978f06a09dd2a3979b9790980fda51d18aa2f5e  morse-firmware.tgz
907220a13ff2d3d9c3fbb88bd428d608cfe7866912d9aca0b45f46d1e57d0f09  idf6.patch
SUMS
)
mkdir -p .build
cd "$(mktemp -d "$PWD/.build/$role-$flash.XXXXXX")"
echo "Scratch directory $PWD"
tar -xzf "$cache/source.tgz" --strip-components=1
tar -xzf "$cache/mm-iot-sdk.tgz" --strip-components=1 -C halow/components/mm-iot-sdk
tar -xzf "$cache/morse-firmware.tgz" --strip-components=1 -C halow/components/firmware/morse-firmware

# Rebase the community patch on 2.14.3-esp32-1. Only paths and diff context changed.
sed -e 's|halow/examples/softap/|halow/examples/ap_mode/|g' \
    -e 's|^ add_subdirectory(components)$| idf_component_get_property(component_version ${COMPONENT_NAME} COMPONENT_VERSION)|' \
    -e 's|^ version: "2.11.2-esp32-2"$| version: "2.14.3-esp32-1"|' \
    "$cache/idf6.patch" > port.patch
echo 'd69ad4d778497cdbaa284f33a8fc4b11335601816c6063dca4470fde47062505  port.patch' | shasum -a 256 -c -
patch -p1 -f -F0 < port.patch
if [[ "$role" == porting_assistant ]]; then
    patch -p1 -f -F0 < "$kit/mm6108-check.patch"
fi

profile="$PWD/halow/configs/sdkconfig.defaults.seeed_xiao_esp32s3-seeed_xiao_mm6108"
if [[ "$role" == link ]]; then
    if [[ $flash == 16 ]]; then
        patch -p1 -f -F0 < "$kit/ap-only.patch"
    fi
    base=halow/examples
    mkdir -p "$base/link/main"
    cp "$kit"/Link/{radio.c,radio.h} "$base/link/main/"
    if [[ $transport == media ]]; then
        cp "$kit/Link/link.cpp" "$base/link/main/"
        cp "$kit"/Media/{media.cpp,media.hpp,stream.cpp,stream.hpp,udp.cpp,udp.hpp,signal.hpp,CMakeLists.txt} "$base/link/main/"
        if [[ $flash == 8 ]]; then
            cp "$kit"/Media/{capture.cpp,capture.hpp} "$base/link/main/"
        fi
    elif [[ $transport == delivery || $transport == delivery-8s ]]; then
        cp "$kit"/Delivery/{main.cpp,exchange.cpp,exchange.hpp,store.cpp,store.hpp,delivery.cpp,delivery.hpp,CMakeLists.txt} "$base/link/main/"
    else
        cp "$kit"/Link/{link.cpp,probe.cpp,probe.hpp,stream.cpp,stream.hpp,CMakeLists.txt} "$base/link/main/"
    fi
    sed "s/^CONFIG_HALOW_COUNTRY_CODE=.*/CONFIG_HALOW_COUNTRY_CODE=\"$country\"/" \
        "$kit/Link/sdkconfig.defaults" > "$base/link/sdkconfig.defaults"
    cp "$base/sta_connect/main/idf_component.yml" "$base/link/main/"
    if [[ $transport == media ]]; then
        cat "$kit/Media/psram.defaults" >> "$base/link/sdkconfig.defaults"
        if [[ $flash == 8 ]]; then
            echo '  espressif/esp32-camera: "2.2.0"' >> "$base/link/main/idf_component.yml"
        fi
    fi
    if [[ $transport == delivery || $transport == delivery-8s ]]; then
        cp "$kit/Delivery/partitions.csv" "$base/link/"
        if [[ $transport == delivery-8s ]]; then
            patch -p0 -f -F0 -d "$base/link/main" < "$kit/Delivery/scan.patch"
        fi
    else
        cp "$base/ap_mode/partitions.csv" "$base/link/"
    fi
    sed 's/project(sta_connect)/project(link)/' "$base/ap_mode/CMakeLists.txt" > "$base/link/CMakeLists.txt"
fi
cd "halow/examples/$role"
export SDKCONFIG_DEFAULTS="$PWD/sdkconfig.defaults;$profile"
if [[ "$role" == porting_assistant || "$role" == link ]]; then
    cat > bench.defaults <<CONFIG
CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG=y
CONFIG_ESPTOOLPY_FLASHMODE_DIO=y
CONFIG_ESPTOOLPY_FLASHFREQ_40M=y
CONFIG_ESPTOOLPY_FLASHSIZE_${flash}MB=y
CONFIG_PARTITION_TABLE_CUSTOM=y
CONFIG
    if [[ "$role" == link && "$flash" == 16 ]]; then
        echo CONFIG_HALOW_AP_MODE=y >> bench.defaults
    fi
    SDKCONFIG_DEFAULTS+=";$PWD/bench.defaults"
fi
export IDF_COMPONENT_CHECK_NEW_VERSION=0
tcp=OFF
if [[ $transport == tcp ]]; then tcp=ON; fi
idf.py -B build -DPROJECT_VER=1 -DIDF_TARGET=esp32s3 -DSDKCONFIG="$PWD/build/sdkconfig" -DHALOW_BENCH_TCP="$tcp" reconfigure
cmake --build build --parallel "${JOBS:-4}"
if [[ "$role" == link ]]; then
    grep -Fx "CONFIG_HALOW_COUNTRY_CODE=\"$country\"" build/sdkconfig
    if [[ "$flash" == 16 ]]; then
        grep -Fx 'CONFIG_HALOW_AP_MODE=y' build/sdkconfig
    else
        grep -Fx '# CONFIG_HALOW_AP_MODE is not set' build/sdkconfig
    fi
else
    grep -Fx 'CONFIG_HALOW_COUNTRY_CODE="??"' build/sdkconfig
fi
grep -Fx 'CONFIG_MM_CHIP_MM6108=y' build/sdkconfig
grep -Fx 'CONFIG_MM_BCF_FILE="bcf_fgh100mhaamd.bin"' build/sdkconfig
grep -Fx '# CONFIG_HALOW_PS_MODE is not set' build/sdkconfig
case "$role" in
    porting_assistant|link)
        image=$role
        grep -Fx "CONFIG_ESPTOOLPY_FLASHSIZE=\"${flash}MB\"" build/sdkconfig
        grep -Fx 'CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG=y' build/sdkconfig
        grep -Fx 'CONFIG_PARTITION_TABLE_CUSTOM=y' build/sdkconfig
        ;;
    ap_mode)
        image=sta_connect
        grep -Fx 'CONFIG_HALOW_AP_MODE=y' build/sdkconfig
        grep -Fx 'CONFIG_ESPTOOLPY_FLASHSIZE="4MB"' build/sdkconfig
        ;;
    sta_connect)
        image=sta_connect
        grep -Fx '# CONFIG_HALOW_AP_MODE is not set' build/sdkconfig
        grep -Fx 'CONFIG_ESPTOOLPY_FLASHSIZE="2MB"' build/sdkconfig
        ;;
esac
wc -c "build/$image.bin"
shasum -a 256 "build/$image.bin" build/bootloader/bootloader.bin build/partition_table/partition-table.bin

if [[ "$role" == link || "$role" == porting_assistant ]]; then
    bcf=build/esp-idf/halow/components/firmware/bcf_fgh100mhaamd.bin.mbin
    python3 -B "$kit/bcf.py" "build/$image.bin" "$bcf"
    if [[ "$role" == link ]]; then
        python3 -B "$kit/../../tools/sdk.py" flags "$PWD/build"
        if ! python3 -B "$kit/bcf.py" "build/$image.bin" "$bcf" --require "$country" >/dev/null; then
            echo "Built for startup diagnostics only. Missing region $country." >&2
            [[ $country == CA ]] || exit 1
        fi
    fi
fi
