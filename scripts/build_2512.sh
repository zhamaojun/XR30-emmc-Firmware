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
for cmd in curl git python3 make gcc g++ gawk rsync unsquashfs; do command -v "$cmd"; done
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
python3 scripts/xr30_2512.py prepare "${args[@]}"
git -C "$src" diff --stat > "$ev/patch-stat.txt"
make -C "$src" defconfig 2>&1 | tee "$ev/defconfig.log"
python3 scripts/xr30_2512.py verify "${args[@]}"
make -C "$src" prereq V=s
make -C "$src" -j4 download V=s
jobs=$(nproc)
if ((jobs > 4)); then jobs=4; fi
make -C "$src" -j"$jobs" V=s world 2>&1 | tee work/compile.log || {
    # Ignore echoed recipes and non-fatal host tool cleanups. Save context even if no diagnostic matches.
    LC_ALL=C grep -aEm 30 ':[0-9]+(:[0-9]+)?: (fatal )?error:|^ *ERROR: |: undefined reference to |^collect2: error:|No space left on device' \
        work/compile.log | cut -c1-1024 | tee "$ev/first-errors.txt" || true
    tail -n 120 work/compile.log | cut -c1-1024 > "$ev/build-tail.txt"
    exit 1
}
python3 scripts/inspect_2512.py "${args[@]}"
