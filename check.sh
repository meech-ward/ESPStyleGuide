#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"
case "${1:-host}" in
    latest|firmware|linux|esp32c6|esp32s3|modules|board|starter|air|sense|card|wifi|ble|air-ble|display|stream|preview|link|socket|light|https|upload)
        if [[ -z ${IDF_PATH:-} ]] || ! command -v idf.py >/dev/null; then
            echo "Activate the current ESP-IDF release first. See README.md." >&2
            exit 1
        fi
        ;;
esac
set -u

check_handbook() {
    python3 -B tools/test_handbook.py
    python3 -B tools/handbook.py
    python3 -B Scripts/check-starter.py
    sh Scripts/check-skill.sh
    ./Examples/Lessons/check.sh
}

case "${1:-host}" in
    guide)
        check_handbook
        ;;
    host)
        check_handbook
        ./ESPStateLab/check.sh
        ./ESPStateLab/Async/check.sh
        python3 -B ESPStateLab/Async/replay.py esp32c6 ESPStateLab/Async/c6.txt
        python3 -B ESPStateLab/Async/replay.py esp32s3 ESPStateLab/Async/sense.txt
        ./ESPStorageLab/check.sh
        ./Research/check.sh
        ./Examples/AudioBuffer/check.sh
        ./Examples/Control/check.sh
        ./Examples/Composition/check.sh
        ./Examples/Preview/host.sh
        ./Examples/HttpsSample/check.sh
        ./Examples/Control/Wifi/Upload/check.sh
        ./Examples/SocketClient/check.sh
        ./Examples/ConnectedLight/check.sh
        python3 -B ESPStateLab/Async/test_replay.py
        python3 -B Examples/Control/Wifi/test_recovery.py
        python3 -B Examples/Control/Wifi/Recovery/replay.py
        python3 -B Examples/Control/Wifi/Recovery/test_replay.py
        python3 -B Examples/Control/Wifi/Recovery/replay_nack.py
        python3 -B Examples/Control/Wifi/Recovery/test_replay_nack.py
        ./Examples/Control/Wifi/check.sh
        ./Examples/Control/Wifi/BleLatestTest/check.sh
        ./Examples/LoRa/check.sh
        ./Examples/LoRa/Pair/check.sh
        ./Examples/Gnss/check.sh
        ./Examples/HaLow/check.sh
        python3 -B Examples/Control/Ble/test_session.py
        ./Examples/Control/Ble/CentralTest/check.sh
        python3 -B Examples/Control/Ble/session.py replay --runs 3 Examples/Control/Ble/results-air-check.txt
        ./Examples/AirBle/check.sh
        python3 -B Examples/Control/Wifi/test_flow.py
        python3 -B Examples/Control/Wifi/check_flow.py
        python3 -B Examples/Control/Wifi/Coexist/replay_run.py
        python3 -B Examples/Control/Wifi/Coexist/test_replay.py
        python3 -B Examples/Control/Wifi/Coexist/check_restart.py
        python3 -B Examples/AirStation/test_usb_replay.py
        air_digest=dc82a1d40c8eab8972de969eacd1b1dc79d45ad498d7664d47d3532d1dd7fe54
        python3 -B Examples/AirStation/usb_replay.py Examples/AirStation/results-scd40.txt --elf "$air_digest"
        python3 -B Examples/AirStation/usb_replay.py Examples/AirStation/results-scd40-restart.txt --elf "$air_digest" --interrupt --boots 1
        python3 -B Examples/AirStation/History/check.py
        python3 -B Examples/Control/Wifi/test_sensor_trial.py
        python3 -B Examples/Control/Wifi/test_drop_trial.py
        python3 -B Examples/AirDisplay/test_real_station.py
        python3 -B Examples/AirStation/History/check_paired.py
        python3 -B Examples/AirStation/History/test_paired.py
        python3 -B Examples/AirStation/History/viewer/test_report.py
        ./Examples/AirDisplay/check.sh
        python3 -B -m unittest discover -s Examples/AirDisplay/Reuse
        ./Examples/components/bench_wifi/check.sh
        ./Examples/RoomMonitor/check.sh --cpp
        ./Examples/OfflineStorage/check.sh
        python3 -B Examples/RoomMonitor/Archive/test_reconcile.py
        python3 -B Examples/RoomMonitor/Archive/durable_sdk.py
        python3 -B Examples/RoomMonitor/Host/test_observe.py
        python3 -B Examples/RoomMonitor/Host/test_capture.py
        python3 -B Examples/RoomMonitor/Trial/test_report.py
        python3 -B Examples/RoomMonitor/Trial/test_timing.py
        python3 -B Examples/RoomMonitor/Trial/test_views.py
        python3 -B Examples/RoomMonitor/Trial/test_ble.py
        python3 -B Examples/RoomMonitor/Trial/test_outage.py
        python3 -B Examples/RoomMonitor/Trial/test_workers.py
        python3 -B Examples/RoomMonitor/Trial/test_competing_edits.py
        python3 -B Examples/RoomMonitor/Trial/replay.py
        ./Examples/SenseCard/check.sh
        ./Examples/SenseCard/File/check.sh
        python3 -B Examples/SenseStream/test_verify.py
        python3 -B Examples/SenseStream/replay.py
        python3 -B Examples/SenseStream/replay.py --cancel Examples/SenseStream/results/loop-startup.txt
        python3 -B Examples/Bench/test_bench.py
        python3 -B Examples/Bench/replay.py
        python3 -B Research/Board/analyze.py --runs 3 Examples/Bench/results/plus.txt
        ./Examples/LoRa/Delivery/check.sh
        ./Examples/LoRa/Sleep/check.sh
        ./Examples/LoRa/IrqWake/check.sh
        ./Examples/LoRa/PacketWake/check.sh
        ./Examples/Gnss/Backlog/check.sh
        ./Examples/TimerWake/check.sh
        ./Examples/Power/check.sh
        ;;
    air)
        ./Examples/AirStation/build.sh "${2:-esp32c6}"
        ./Examples/AirStation/DriverTest/check.sh
        ;;
    starter) ./Examples/Starter/build.sh "${2:-c6}" ;;
    sense) ./Examples/SenseCheck/build.sh ;;
    card)
        case "${2:-probe}" in
            probe) ./Examples/SenseCard/build.sh ;;
            file) ./Examples/SenseCard/File/build.sh ;;
            *) echo "Usage: ./check.sh card [probe|file]" >&2; exit 2 ;;
        esac
        ;;
    wifi)
        ./Examples/Control/Wifi/build.sh "${2:-generated}"
        if [[ ${2:-generated} == sensor || ${2:-generated} == coexist* ]]; then
            ./Examples/Control/Wifi/SamplerTest/check.sh
        fi
        ;;
    air-ble)
        ./Examples/AirBle/build.sh "${2:-pair}"
        if [[ ${2:-pair} == pair ]]; then
            python3 -B Examples/Composition/check_services.py
        fi
        ;;
    ble) ./Examples/Control/Ble/build.sh "${2:-esp32c6}" ;;
    display) ./Examples/AirDisplay/build.sh "${2:-station}" ;;
    preview) ./Examples/Preview/build.sh ;;
    stream) ./Examples/SenseStream/build.sh "${2:-wifi}" ;;
    link) ./Examples/LocalLink/build.sh ;;
    socket) ./Examples/SocketClient/build.sh ;;
    upload) ./Examples/Control/Wifi/Upload/build.sh "${2:-}" ;;
    https) ./Examples/HttpsSample/build.sh "${2:-}" ;;
    light) ./Examples/ConnectedLight/build.sh "${2:-light}" ;;
    latest) python3 tools/sdk.py latest ;;
    firmware) python3 -B Scripts/check-firmware.py ;;
    board) ./Research/Board/build.sh "${2:-size}" ;;
    replay) python3 -B Research/Board/analyze.py --runs 3 Research/Board/results-{size,selective,speed}.txt ;;
    linux)
        builds=(Research/Measure/.build/linux)
        python3 tools/sdk.py linux "${builds[@]}"
        ./Research/Measure/measure.sh linux
        python3 tools/sdk.py flags "${builds[@]}"
        ;;
    esp32c6|esp32s3)
        ./ESPStateLab/build.sh "$1"
        ./ESPStorageLab/build.sh "$1"
        ;;
    modules)
        python3 tools/sdk.py modules
        ./Research/Modules/check.sh
        ;;
    *) echo "Usage: ./check.sh [guide|host|latest|firmware|linux|esp32c6|esp32s3|modules|starter [c6|sense|plus]|air [esp32c6|esp32s3]|sense|card [probe|file]|wifi [generated|sensor|coexist|coexist-watch|coexist-faults|coexist-nack|plus|plus-burst]|ble [esp32c6|esp32s3|sense|bench]|air-ble [pair|sensor|sense]|display [station|fixture|panel|panel-trace|panel-timing|panel-reuse|panel-fixture|demo|touch]|stream [wifi|loopback]|preview|link|socket|https CA_FILE|upload CA_FILE|light [light|sign|timing]|board [size|selective|speed]|replay]" >&2; exit 2 ;;
esac
