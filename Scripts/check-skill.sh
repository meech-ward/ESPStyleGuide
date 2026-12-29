#!/bin/sh
# Exercise the installed helper against a disposable local main branch.
set -eu
cd "$(dirname "$0")/.."
work=$(mktemp -d)
trap 'rm -R "$work"' EXIT
work=$(cd "$work" && pwd -P)
export HOME="$work" XDG_CACHE_HOME="$work/cache with spaces"
export GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL="$work/gitconfig" GIT_ALLOW_PROTOCOL=file
unset CDPATH SAM_ESP_GUIDE GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_CONFIG_COUNT
git config --file "$GIT_CONFIG_GLOBAL" "url.file://$work/source.insteadOf" https://github.com/meech-ward/ESPStyleGuide.git
git init --quiet -b main "$work/source"
# Copy the entry points only. No SDK, board, or remote service is involved.
for page in AGENTS.md STYLE_GUIDE.md ESP_IDF.md Cpp/Results.md Idf/Tasks.md Hardware/README.md Examples/README.md; do
  mkdir -p "$work/source/$(dirname "$page")"
  cp "$page" "$work/source/$page"
done
cp -R skills/sam-esp "$work/installed"
test -s "$work/installed/LICENSE"
test -s "$work/installed/SKILL.md"
cd "$work/source"
git config user.name Fixture
git config user.email fixture@example.invalid
git add .
git commit -qm first

guide() { sh "$work/installed/scripts/guide.sh"; }
cache=$XDG_CACHE_HOME/sam-esp
# A concurrent first load may create two copies. Both readers must get a complete revision.
guide > "$work/one" &
first=$!
guide > "$work/two"
wait "$first"
for file in one two; do
  path=$(cat "$work/$file")
  test "${path##*/}" = "$(git rev-parse HEAD)"
  cmp STYLE_GUIDE.md "$path/STYLE_GUIDE.md"
done
before=$(guide)

# An interrupted download must never stall the next task or change an existing reader.
mkdir "$cache/refresh.lock" "$cache/copy.interrupted"
printf '\nNew preference.\n' >> STYLE_GUIDE.md
git commit -qam second
after=$(guide)
cmp STYLE_GUIDE.md "$after/STYLE_GUIDE.md"
git show HEAD~1:STYLE_GUIDE.md | cmp - "$before/STYLE_GUIDE.md"

# A damaged cache entry can be downloaded again, even at the same revision.
mv "$after/Hardware" "$work/damaged"
repaired=$(guide)
cmp Hardware/README.md "$repaired/Hardware/README.md"

# A complete but edited snapshot cannot be returned as the upstream revision.
printf 'Local edit.\n' >> "$repaired/Cpp/Results.md"
repaired=$(guide)
cmp Cpp/Results.md "$repaired/Cpp/Results.md"

# Reject a partial update. A bad explicit override must fail instead of reading upstream.
mv Idf/Tasks.md "$work/missing"
git commit -qam incomplete
test "$(guide 2> "$work/warning")" = "$repaired"
test -s "$work/warning"
if (SAM_ESP_GUIDE="$PWD" guide) > "$work/path" 2> "$work/error"; then exit 1; fi
test ! -s "$work/path"
test -s "$work/error"
git restore --source=HEAD~1 Idf/Tasks.md

# Losing the remote preserves the last good copy. A local guide also works with no cache.
cd "$work"
mv source 'my guide'
test "$(guide 2> warning)" = "$repaired"
grep -Fq "${repaired##*/}" warning
if (XDG_CACHE_HOME="$work/empty" guide) > path 2> error; then exit 1; fi
test ! -s path
test -s error
# A file in place of a directory works even on CI hosts running as root.
: > unavailable
export XDG_CACHE_HOME="$work/unavailable"
if guide > path 2> error; then exit 1; fi
test ! -s path
grep -q SAM_ESP_GUIDE error
test "$(SAM_ESP_GUIDE="$work/my guide" guide)" = "$work/my guide"
echo 'Verified concurrent loads, recovery, offline use and local overrides.'
