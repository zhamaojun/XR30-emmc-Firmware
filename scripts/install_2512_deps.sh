#!/usr/bin/env bash
# Only for the disposable Ubuntu 24.04 GitHub runner. Never edit system APT sources.
set -euo pipefail
[[ ${GITHUB_ACTIONS:-} == true && ${RUNNER_OS:-} == Linux && -n ${RUNNER_TEMP:-} ]]
packages=(
    build-essential clang flex bison gawk gcc-multilib g++-multilib gettext git
    libncurses-dev libssl-dev libelf-dev python3-setuptools python3-pyelftools python3-dev
    rsync swig unzip zlib1g-dev file wget curl qemu-utils cmake ninja-build pkgconf zstd
    xz-utils squashfs-tools libfuse-dev libgmp-dev libmpc-dev libmpfr-dev patch perl bzip2
    time ccache libarchive-tools libxml-parser-perl jq xsltproc lua5.1
)
# Host parsers only. Do not replace an existing busybox package with a conflicting variant.
if ! command -v busybox >/dev/null; then packages+=(busybox-static); fi
if ! command -v ruby >/dev/null; then packages+=(ruby); fi
missing=()
for pkg in "${packages[@]}"; do
    if [[ $(dpkg-query -W -f='${db:Status-Status}' "$pkg" 2>/dev/null) != installed ]]; then
        missing+=("$pkg")
    fi
done
df -h .
if (( ! ${#missing[@]} )); then exit 0; fi

apt=(apt-get -o Acquire::Retries=2 -o Acquire::http::Timeout=30 -o Acquire::https::Timeout=30)
install=(install -y --no-install-recommends "${missing[@]}")
fetch() {
    sudo timeout -k 15s 2m "${apt[@]}" -o APT::Update::Error-Mode=any update || return 1
    sudo timeout -k 15s 6m "${apt[@]}" --download-only "${install[@]}"
}

if ! fetch; then
    echo '::warning::Runner APT fetch failed or timed out; trying the official Ubuntu archive once.'
    sources="$RUNNER_TEMP/xr30-noble.list"
    key=/usr/share/keyrings/ubuntu-archive-keyring.gpg
    for suite in noble noble-updates noble-security; do
        host=archive.ubuntu.com
        if [[ $suite == noble-security ]]; then host=security.ubuntu.com; fi
        echo "deb [signed-by=$key] https://$host/ubuntu $suite main restricted universe multiverse"
    done > "$sources"
    apt+=(-o "Dir::Etc::sourcelist=$sources" -o Dir::Etc::sourceparts=-)
    fetch
fi
# No retry around dpkg: a slow network must not interrupt or repeat package installation.
sudo env DEBIAN_FRONTEND=noninteractive "${apt[@]}" --no-download "${install[@]}"
df -h .
