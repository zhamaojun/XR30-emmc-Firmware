#!/usr/bin/env python3
"""Offline READ-ONLY XR30 eMMC sysupgrade preflight. Never invokes flashing commands.

Input 1: stdout captured by scripts/router_audit_readonly.sh on the actual router.
Input 2: self-built sysupgrade.bin tar image, matched to an independently
recorded SHA-256. Neither U-Boot compatibility nor authenticity is established.
"""
import argparse
from collections import deque
import pathlib
import re
import sys
import tarfile

from verify_images import sha256
from xr30_image import LEGACY, NATIVE, inspect_image

# This unit's historical user area, not a generic XR30 GPT template.
# Inclusive 512-byte sector ranges from docs/verified-device-layout.md.
LAYOUT = {
    'mmcblk0p1': ('u-boot-env', 8192, 9215),
    'mmcblk0p2': ('factory', 9216, 13311),
    'mmcblk0p3': ('fip', 13312, 17407),
    'mmcblk0p4': ('kernel', 17408, 82943),
    'mmcblk0p5': ('rootfs', 82944, 4178943),
    'mmcblk0p6': ('', 4179968, 119781375),
}
USER_SECTORS = 119783424


def number(value):
    if not re.fullmatch(r'[1-9][0-9]{0,18}', value):
        raise ValueError('Expected a positive decimal size or start sector')
    return int(value)


def load_audit(path):
    """Consume a single ordered collector transcript. Never echo raw audit values."""
    rows = deque(line.split('|') for line in path.read_text(encoding='utf-8-sig').splitlines())

    def next_is(tag):
        return bool(rows) and rows[0][0] == 'XR30_' + tag

    def take(tag, width=1):
        if not next_is(tag) or len(rows[0]) != width + 1:
            raise ValueError(f'Missing, misplaced or malformed XR30_{tag}')
        return rows.popleft()[1:]

    def group(tag, width):
        while next_is(tag):
            yield take(tag, width)

    version, = take('AUDIT_VERSION')
    if version not in ('1', '2') or take('READONLY') != ['YES']:
        raise ValueError('Expected read-only audit version 1 or 2')
    board, = take('BOARD')
    if next_is('MODEL'):
        take('MODEL')
    bootargs, = take('BOOTARGS')
    if version == '1' and next_is('DISTRO'):
        take('DISTRO', 2)
    take('PARTITIONS_BEGIN', 0)
    parts = {}
    for label, dev, size, *start in group('PART', 4 if version == '2' else 3):
        if dev in parts or not dev:
            raise ValueError('Missing or duplicate partition device, including unlabeled partitions')
        parts[dev] = (label, number(size), number(start[0]) if start else None)
    take('PARTITIONS_END', 0)
    take('MMC_DEVICES_BEGIN', 0)
    mmc = {}
    for dev, size in group('MMC', 2):
        if dev in mmc or dev not in ('mmcblk0', 'mmcblk0boot0', 'mmcblk0boot1'):
            raise ValueError('Invalid or duplicate MMC device')
        mmc[dev] = number(size)
    take('MMC_DEVICES_END', 0)
    env = {}
    for key, value in group('BOOTENV', 2):
        if key in env or key not in ('dual_boot.current_slot', 'bootconf', 'boot_part', 'bootcount'):
            raise ValueError('Duplicate or unexpected boot environment key')
        env[key] = value
    mounts = {}
    for source, target, kind in group('MOUNT', 3):
        if target in mounts or not (source and target and kind):
            raise ValueError('Duplicate mount point or missing mount information')
        mounts[target] = (source, kind)
    p6 = take('P6_MOUNT')[0] if version == '2' else None
    upgrade, = take('SYSUPGRADE')
    if take('AUDIT_COMPLETE') != ['YES'] or rows:
        raise ValueError('Audit incomplete or trailing records present')
    return board, audit_errors(version, bootargs, parts, mmc, env, mounts, p6, upgrade)


def audit_errors(version, bootargs, parts, mmc, env, mounts, p6, upgrade):
    errors = []
    if version == '1':
        errors.append('REVIEW: v1 lacks start sectors and direct p6 mount evidence; diagnostic only')
    if mmc.get('mmcblk0') != USER_SECTORS * 512:
        errors.append('Missing or unexpected eMMC user area size')
    if len(mmc) != 3 or mmc.get('mmcblk0boot0') != mmc.get('mmcblk0boot1') or any(n % 512 for n in mmc.values()):
        errors.append('REVIEW: incomplete or inconsistent MMC device sizes')
    if parts.keys() != LAYOUT.keys():
        errors.append('Expected exactly mmcblk0p1 through mmcblk0p6, no alternate partitions')
    for dev, (label, first, last) in LAYOUT.items():
        if dev not in parts:
            continue
        actual, size, start = parts[dev]
        if actual != label or size != (last - first + 1) * 512 or (version == '2' and start != first):
            errors.append(f'{dev} label, capacity or sector range differs from the recorded GPT')
    if env.get('dual_boot.current_slot') != '0' or {'boot_part', 'bootconf'} & env.keys():
        errors.append('REVIEW: need a single explicit slot 0 and no ambiguous boot_part or bootconf')
    roots = [arg for arg in bootargs.split() if arg.startswith('root=')] if version == '1' else bootargs.split()
    if roots != ['root=PARTLABEL=rootfs']:
        errors.append('Expected exactly one root=PARTLABEL=rootfs selector')
    if mounts.get('/rom') != ('/dev/mmcblk0p5', 'squashfs'):
        errors.append('Expected squashfs /rom directly on /dev/mmcblk0p5')
    if version == '2':
        device, kind = mounts.get('/overlay', ('', ''))
        if (mounts.keys() != {'/', '/rom', '/overlay'} or mounts.get('/', ('', ''))[1] != 'overlay'
                or not re.fullmatch(r'/dev/loop[0-9]+', device) or kind != 'f2fs'):
            errors.append('REVIEW: expected overlay root and f2fs loop mount at /overlay')
    if p6 != 'NO' or any(src == '/dev/mmcblk0p6' for src, _ in mounts.values()):
        errors.append('REVIEW: p6 directly mounted or its mount state is unknown')
    if upgrade != 'FOUND':
        errors.append('Missing sysupgrade on the running system')
    return errors


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--audit', required=True, type=pathlib.Path)
    ap.add_argument('--image', required=True, type=pathlib.Path)
    ap.add_argument('--target', choices=(LEGACY, NATIVE), required=True,
                    help='Target declared by your build .config (not what you wish device was)')
    ap.add_argument('--expected-sha256', help='Independent archive SHA-256; diagnostic only if omitted')
    args = ap.parse_args()
    board, errors = load_audit(args.audit)
    entries = inspect_image(args.image, args.target)
    digest = sha256(args.image)
    print('Image SHA-256:', digest)
    if not args.expected_sha256:
        errors.append('REVIEW: supply an independently recorded --expected-sha256 for the intended archive')
    elif not re.fullmatch('[0-9a-fA-F]{64}', args.expected_sha256) or digest != args.expected_sha256.lower():
        errors.append('Image SHA-256 does not match the intended archive')
    print('Actual board:', board if board in (NATIVE, LEGACY) else 'UNKNOWN')
    print('Build target:', args.target)
    if board != args.target:
        errors.append('Running device board_name differs from build target: do NOT force-flash')
    for image_part in ('kernel', 'root'):
        print(f'Image {image_part}: {entries[image_part]:,} bytes')
    warnings = [
        'Manually verify the current upgrade scripts, active boot path and loop backing device.',
        'Checksums do not authenticate signatures or establish U-Boot compatibility.',
        'No GPT/BL2/FIP/factory writing or backup occurs here.',
        'Actual upgrade may change overlay/config; back up to an external computer first.',
    ]
    print('\nPREFLIGHT RESULT:', 'BLOCKED' if errors else 'BASIC CHECKS PASSED (NOT FLASH APPROVAL)')
    for x in errors:
        print('BLOCKER:', x)
    for x in warnings:
        print('NOTE:', x)
    return 2 if errors else 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (ValueError, OSError, tarfile.TarError) as exc:
        print('PREFLIGHT ERROR:', exc, file=sys.stderr)
        sys.exit(2)
