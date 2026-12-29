#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
lfs=$(python3 -B prepare.py)
temp=$(mktemp -d)
cleanup() {
    for file in "$temp"/lfs.o "$temp"/lfs_util.o "$temp"/check; do
        if [[ -f "$file" ]]; then
            unlink "$file"
        fi
    done
    rmdir "$temp"
}
trap cleanup EXIT
flags=(-O2 -DNDEBUG -DLFS_NO_MALLOC -DLFS_NO_DEBUG -DLFS_NO_WARN -DLFS_NO_ERROR -I"$lfs")
if [[ "${SANITIZE:-0}" == 1 ]]; then
    flags+=(-fsanitize=address,undefined -fno-sanitize-recover=all -fno-omit-frame-pointer)
fi
for file in lfs lfs_util; do
    "${CC:-cc}" -std=c17 "${flags[@]}" -c "$lfs/$file.c" -o "$temp/$file.o"
done
"${CXX:-c++}" -std=c++26 "${flags[@]}" -Wall -Wextra -Werror -fno-exceptions -fno-rtti \
    -ITests -I. -I../Common little_fs.cpp Tests/check.cpp "$temp"/*.o -o "$temp/check"
"$temp/check"
