#!/usr/bin/env bash
# Run on a verified trunk. The parent stays up and keeps its existing settings.
set -euo pipefail
cd "$(dirname "$0")"
case ${4:-} in
    isolated|pair|udp-long|tcp-long) [[ $# == 4 ]] || exit 2 ;;
    audio|video|resume|media) ;;
    *) echo "Usage: $0 INTERFACE AP_VID STA_VID isolated|pair|udp-long|tcp-long|audio|video|resume|media [options]" >&2
       exit 2 ;;
esac
parent=$1
[[ $parent =~ ^[[:alnum:]_][[:alnum:]_.-]{0,14}$ && $parent != lo && $2 != "$3" ]] || exit 2
for vid in "$2" "$3"; do
    [[ $vid =~ ^[1-9][0-9]{0,3}$ ]] && (( vid >= 2 && vid < 4095 )) || exit 2
done
[[ $4 != pair && $4 != *-long || -x .build/bridge ]] || { echo 'Run ./check.sh first.' >&2; exit 1; }
ip link show dev "$parent" >/dev/null

scratch=$(mktemp -d)
children=()
interfaces=()
cleanup() {
    # Explicit deletion lets another check reuse both IDs immediately, even
    # while the kernel finishes tearing down the old namespaces.
    for item in "${interfaces[@]}"; do
        nsenter -t "${item%:*}" --net ip link del "${item#*:}" || true
    done
    for pid in "${children[@]}"; do
        kill "$pid" 2>/dev/null || true
        wait "$pid" 2>/dev/null || true
    done
    rm -f "$scratch"/{left,right}
    rmdir "$scratch"
}
trap cleanup EXIT
start_endpoint() {
    # Set the policy only after unshare succeeds, before creating any VLAN.
    unshare --net sh -ec '
        echo 0 > /proc/sys/net/ipv4/ip_forward
        if [ -d /proc/sys/net/ipv6/conf ]; then
            echo 0 > /proc/sys/net/ipv6/conf/all/forwarding
            echo 1 > /proc/sys/net/ipv6/conf/default/disable_ipv6
            echo 1 > /proc/sys/net/ipv6/conf/all/disable_ipv6
        fi
        touch "$1"
        exec sleep 120
    ' sh "$scratch/$1" &
    endpoint=$!
    children+=("$endpoint")
    for _ in {1..100}; do
        [[ -f $scratch/$1 ]] && return 0
        sleep .02
    done
    return 1
}
start_endpoint left
left=$endpoint
start_endpoint right
right=$endpoint

# Create each tagged interface directly inside a temporary namespace.
# No address, default route or bridge is added to the parent namespace.
attach() {
    local pid=$1 vid=$2 side=$3 link
    ip link add link "$parent" name test"$vid" netns "$pid" \
        address "02:00:00:00:00:0$side" type vlan id "$vid"
    interfaces+=("$pid:test$vid")
    nsenter -t "$pid" --net sh -ec '
        test "$(cat /proc/sys/net/ipv4/ip_forward)" = 0
        if [ -d /proc/sys/net/ipv6/conf ]; then
            test "$(cat /proc/sys/net/ipv6/conf/"$1"/disable_ipv6)" = 1
        fi
    ' sh "test$vid"
    nsenter -t "$pid" --net ip addr add "192.0.2.$side/24" dev test"$vid"
    nsenter -t "$pid" --net ip link set test"$vid" up
    link=$(nsenter -t "$pid" --net ip -o link show dev "test$vid")
    [[ $link == *LOWER_UP* ]] || { echo "VLAN $vid has no carrier" >&2; exit 1; }
}

check_isolation() {
    local sender=$1 source=$2 receiver=$3 target=$4 status=0 failed learned
    # A one-way leak can teach the other end our MAC even if no reply arrives.
    nsenter -t "$sender" --net ip -4 neigh flush to "$target"
    nsenter -t "$receiver" --net ip -4 neigh flush to "$source"
    nsenter -t "$sender" --net ping -n -c 1 -W 5 "$target" >/dev/null || status=$?
    failed=$(nsenter -t "$sender" --net ip -4 neigh show to "$target" nud failed)
    learned=$(nsenter -t "$receiver" --net ip -4 neigh show to "$source")
    if [[ $status != 1 || -z $failed || -n $learned ]]; then
        echo "Isolation unconfirmed $source -> $target: ping=$status failed='$failed' learned='$learned'" >&2
        exit 1
    fi
    echo "Isolated $source -> $target: ARP failed, no peer entry or ping reply."
}
attach "$left" "$2" 1
attach "$right" "$3" 2
case $4 in
    isolated)
        check_isolation "$left" 192.0.2.1 "$right" 192.0.2.2
        check_isolation "$right" 192.0.2.2 "$left" 192.0.2.1
        ;;
    pair) python3 -B run_pair.py "$left" "$right" ;;
    udp-long|tcp-long) python3 -B run_pair.py "$left" "$right" --protocol "${4%-long}" --long ;;
    media) python3 -B Media/run.py "$left" "$right" "${@:5}" ;;
    audio) python3 -B Audio/run.py "$left" "$right" "${@:5}" ;;
    video) python3 -B Video/run.py "$left" "$right" "${@:5}" ;;
    resume) python3 -B Resume/run.py "$left" "$right" "${@:5}" ;;
esac
