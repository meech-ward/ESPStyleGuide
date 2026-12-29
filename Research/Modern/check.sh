#!/usr/bin/env bash
set -eu
cd "$(dirname "$0")"
build=$(mktemp -d "${TMPDIR:-/tmp}/modern.XXXXXXXX")
trap 'rm -rf "$build"' EXIT
"${CXX:-c++}" -std=c++26 -DHOST_CHECK -O2 -DNDEBUG -fno-rtti -fno-exceptions \
  -Wall -Wextra -Werror check.cpp -o "$build/check"
"${CXX:-c++}" -std=c++26 -Wall -Wextra -Werror -fsyntax-only conversions.cpp
"$build/check"
