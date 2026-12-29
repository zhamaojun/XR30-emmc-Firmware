#!/usr/bin/env bash
# One clean Linux runner per stage. No repository writes, remote release or device access.
set -euo pipefail
cd "$(dirname "$0")/.."
case "${PROFILE:?}" in baseline|performance|full) ;; *) exit 2 ;; esac
: "${LAN_IP:?}"
case "${BUNDLE_CORE:-false}" in true|false) ;; *) exit 2 ;; esac
[[ $(uname -s) == Linux && $EUID != 0 && $PWD != *' '* ]] || {
    echo 'Use an unprivileged Linux build directory without spaces.' >&2; exit 2;
}
for cmd in curl git python3 make gcc g++ gawk rsync unsquashfs patch tar xz zstd; do command -v "$cmd"; done
if [[ $PROFILE != baseline || ${XR30_THROUGH:-baseline} != baseline ]]; then
    for cmd in node ruby busybox luac5.1; do command -v "$cmd"; done
fi
mkdir work  # never reuse .config, a source tree, downloads or output from another profile
src=$PWD/work/openwrt
ev=$PWD/work/evidence
args=("$src" "$PROFILE" "$LAN_IP")
if [[ $PROFILE != baseline && ${BUNDLE_CORE:-false} == true ]]; then args+=(--bundle-core); fi
# OpenWrt's include/target.mk uses PROFILE ?= $(CONFIG_TARGET_PROFILE).
# Keep our stage label out of all child makes, including those run by scripts/feeds.
unset PROFILE
trap 'if [[ -f "$src/.config" && -d $ev ]]; then cp "$src/.config" "$ev/selected-config.txt"; fi' EXIT
mkdir "$ev"
git rev-parse HEAD > "$ev/overlay-sha.txt"
if [[ -n ${GITHUB_RUN_ID:-} ]]; then
    printf '%s/%s/actions/runs/%s/attempts/%s\n' "$GITHUB_SERVER_URL" "$GITHUB_REPOSITORY" \
        "$GITHUB_RUN_ID" "$GITHUB_RUN_ATTEMPT" > "$ev/run-url.txt"
fi
stage() {
    local name=$1 log="work/$1.log" rc
    shift
    case "$name" in preview|defconfig|preflight) log="$ev/$name.log" ;; esac
    echo "== XR30: $name =="
    echo "$name" >> "$ev/stages.txt"
    "$@" 2>&1 | tee "$log" || {
        rc=$?
        printf 'failed: %s (exit %d)\n' "$name" "$rc" | tee -a "$ev/stages.txt"
        # Keep parallel compiler AND patch errors, including the actual failed hunk.
        LC_ALL=C grep -aEm 40 ':[0-9]+(:[0-9]+)?: (fatal )?error:|^ *ERROR: |^Hunk #[0-9]+ FAILED|^Patch failed!|^.*FAILED -- saving rejects|: undefined reference to |^collect2: error:|^fatal: |^curl: |^ERROR\[|No space left on device' \
            "$log" | cut -c1-1024 | tee "$ev/first-errors.txt" || true
        tail -n 120 "$log" | cut -c1-1024 > "$ev/build-tail.txt"
        exit "$rc"
    }
}
# Catch missing high-tier packages before spending hours on two lower tiers.
# Check the end-stage overlay, plugin sources and Kconfig in a separate tree.
if [[ ${args[1]} == baseline && ${XR30_THROUGH:-baseline} != baseline ]]; then
    stage preview python3 scripts/xr30_2512.py preview "$src" "$XR30_THROUGH" "$LAN_IP"
fi
stage prepare python3 scripts/xr30_2512.py prepare "${args[@]}"
git -C "$src" diff --stat > "$ev/patch-stat.txt"
stage defconfig make -C "$src" defconfig
stage verify python3 scripts/xr30_2512.py verify "${args[@]}"
stage prereq make -C "$src" prereq V=s
stage download make -C "$src" -j4 download V=s
stage preflight python3 scripts/preflight_2512.py "$src"
jobs=$(nproc)
if ((jobs > 4)); then jobs=4; fi
stage compile make -C "$src" -j"$jobs" V=s world
stage inspect python3 scripts/inspect_2512.py "${args[@]}"
echo 'passed' >> "$ev/stages.txt"
