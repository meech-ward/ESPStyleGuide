#!/usr/bin/env bash
# Exercise the Ethernet roles on one Linux host with no physical interfaces.
set -euo pipefail
cd "$(dirname "$0")"
[[ -x .build/bridge ]] || { echo 'Run ./check.sh first.' >&2; exit 1; }
if (( $# > 1 )) || [[ $# == 1 && $1 != --one-way ]]; then
    echo "Usage: $0 [--one-way]" >&2
    exit 2
fi
exec unshare --user --map-root-user --net --fork bash -seu -- "$@" <<'LAB'
set -o pipefail

# Model the switch with a VLAN-aware link to a software bridge.
ip link add trunk type veth peer name switch
ip link set trunk up
ip link set switch up
ip link add radio type bridge
for id in 101 102; do
    ip link add link switch name port$id type vlan id "$id"
    ip link set port$id master radio
    ip link set port$id up
done

if [[ ${1:-} == --one-way ]]; then
    # Let requests enter on 102 but block replies and broadcasts going back.
    ip link set port102 type bridge_slave learning off flood off bcast_flood off
    ip link set radio up
    expect_leak() {
        local report
        if report=$(./tagged.sh trunk "$1" "$2" isolated 2>&1); then
            echo "Missed a one-way path" >&2
            return 1
        fi
        # A setup error or a successful ping would not exercise this case.
        [[ $report == *"Isolation unconfirmed $3: ping=1"* &&
           $report == *"FAILED"* && $report == *"learned="*"lladdr "* ]] ||
            { echo "$report" >&2; return 1; }
        echo "Caught one-way path $3 despite unresolved ARP and no ping reply."
    }
    expect_leak 101 102 "192.0.2.2 -> 192.0.2.1"
    expect_leak 102 101 "192.0.2.1 -> 192.0.2.2"
    exit 0
fi

./tagged.sh trunk 101 102 isolated
ip link set radio up
./tagged.sh trunk 101 102 pair
ip link set radio down
./tagged.sh trunk 101 102 isolated
LAB
