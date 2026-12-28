#!/usr/bin/env bash
# Exercise the actual runner preparation with stub commands, never host APT or sudo.
set -euo pipefail
cd "$(dirname "$0")/.."
tmp=$(mktemp -d .xr30-deps.XXXXXXXX)
trap 'rm -f "$tmp/xr30-noble.list" "$tmp/log"; rmdir "$tmp"' EXIT
export GITHUB_ACTIONS=true RUNNER_OS=Linux RUNNER_TEMP=$tmp
function dpkg-query {
    if [[ $mode != ready && ${!#} == squashfs-tools ]]; then return 1; fi
    echo installed
}
function sudo {
    echo "$*" >> "$tmp/log"
    [[ $* != *' build-essential'* ]]
    case "$mode:$*" in
        fallback:*--download-only*|fail:*--download-only*)
            [[ $mode == fallback && $* == *'Dir::Etc::sourcelist='* ]] || return 124 ;;
        install:*--no-download*) return 9 ;;
    esac
    return 0
}
function df { :; }
for mode in ready normal fallback fail install; do
    : > "$tmp/log"
    set +e
    (source scripts/install_2512_deps.sh) | sed 's/^::warning::/simulated warning: /'
    rc=$?
    set -e
    case $mode in
        ready) [[ $rc == 0 && ! -s $tmp/log ]]; continue ;;
        normal) [[ $rc == 0 && ! -f $tmp/xr30-noble.list ]] ;;
        fallback)
            [[ $rc == 0 && $(grep -c 'signed-by=' "$tmp/xr30-noble.list") == 3 ]]
            grep -q 'Dir::Etc::sourcelist=.*--no-download' "$tmp/log" ;;
        fail) [[ $rc == 124 && $(grep -c -- '--download-only' "$tmp/log") == 2 ]]
            if grep -q -- '--no-download' "$tmp/log"; then exit 1; fi
            continue ;;
        install) [[ $rc == 9 ]] ;;
    esac
    [[ $(grep -c -- '--no-download install -y --no-install-recommends squashfs-tools$' "$tmp/log") == 1 ]]
done
echo 'Runner dependency scenarios: OK'
