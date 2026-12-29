#!/usr/bin/env python3
"""Replay both patch series on disposable copies of the exact downloaded sources."""
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from verify_images import sha256
from xr30_2512 import FW_BCM_PATCH, FW_PATCH, require

WIFI = 'mt79xx_20250408-705eb4.tar.xz'
FW4 = 'firewall4-2025.03.17~b6e51575.tar.zst'
ARCHIVES = {
    WIFI: 'b029d7b43c498193092dc6a3c857361c8835ce34bb306561c550ac0539784a78',
    FW4: 'fb563b493411922a8fbddf6a5a6766cffa47f87621e056b8dcf38309091835eb',
}


def replay(folder, target, count):
    patches = sorted(folder.iterdir())
    require(len(patches) == count and all(p.suffix == '.patch' and p.is_file() and not p.is_symlink()
                                          for p in patches), f'unexpected patch series: {folder}')
    for patch in patches:
        print('Applying', patch.name, sha256(patch), flush=True)
        with patch.open('rb') as source:
            result = subprocess.run(['patch', '-f', '-p1'], cwd=target, stdin=source, timeout=30)
        require(result.returncode == 0, f'patch failed: {patch.name}')
    require(not any(target.rglob('*.rej')), f'patch rejects in {folder.name}')
    print('Applied', count, 'patches:', folder.name, flush=True)


def check_fw4(text):
    opts = re.findall(r"^\s*option\s+((?:brcm)?fullcone[46]?)\s+(\S+)", text, re.M)
    require(sorted(opts) == [(k, "'0'") for k in ('brcmfullcone', 'fullcone', 'fullcone4', 'fullcone6')],
            f'unexpected firewall4 defaults: {opts}')


def check_sources(src, scratch):
    for name, digest in ARCHIVES.items():
        archive = src / 'dl' / name
        require(sha256(archive) == digest, f'archive checksum mismatch: {name}')
        print('Verified', name, digest, flush=True)
        # The driver tar is flat. The fw4 tar has a single versioned parent.
        target = scratch / name.split('.')[0]
        target.mkdir()
        cmd = ['tar', '-xf', archive, '-C', target]
        if name == FW4:
            cmd.append('--strip-components=1')
        subprocess.run(cmd, check=True, timeout=90)
        if name == WIFI:
            replay(src / 'package/mtk/drivers/mt_wifi/patches-7673', target, 73)
            for filename in ('embedded/ap/ap_cfg.c', 'embedded/fsm/ap_mgmt_assoc.c', 'os/linux/rt_profile.c'):
                print('Patched tree:', filename, sha256(target / 'mt_wifi' / filename))
        else:
            folder = (src / FW_PATCH).parent
            require(sorted(folder.iterdir()) == [src / FW_PATCH, src / FW_BCM_PATCH], 'fw4 patch order changed')
            replay(folder, target, 2)
            check_fw4((target / 'root/etc/config/firewall').read_text(encoding='utf-8'))
    print('Source preflight passed; compilation and image checks still required.')


if __name__ == '__main__':
    root = Path(sys.argv[1]).resolve()
    try:
        with tempfile.TemporaryDirectory(dir=root.parent) as tmp:
            check_sources(root, Path(tmp))
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        sys.exit(f'ERROR: {exc}')
