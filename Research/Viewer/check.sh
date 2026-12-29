#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
node --test test.mjs

# A passing trace alone does not show the test reaches both ownership checks.
scratch=../../work/viewer
mkdir -p "$scratch"
trial=$(mktemp -d "$scratch/trial.XXXXXXXX")
trap 'rm -rf "$trial"' EXIT
cp test.mjs panel.mjs "$trial/"
ln -s "$PWD/captures.mjs" "$trial/captures.mjs"
reject_without() {
    sed "/$1/d" viewer.mjs > "$trial/viewer.mjs"
    if node --test --test-name-pattern="refresh ignores" "$trial/test.mjs" > "$trial/out" 2>&1; then
        echo "The control passed without $1" >&2
        exit 1
    fi
    grep -Fq "$2" "$trial/out" || { cat "$trial/out"; exit 1; }
    echo "Control rejected without $1 ($2)"
}
reject_without 'socket !== selected' 'old frame ended refresh'
reject_without 'timer !== ticket' 'second timer scheduled'
