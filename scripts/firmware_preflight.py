#!/usr/bin/env python3
"""Offline READ-ONLY XR30 eMMC sysupgrade preflight. Never invokes flashing commands.

Input 1: stdout captured by scripts/router_audit_readonly.sh on the actual router.
Input 2: self-built sysupgrade.bin tar image. Metadata and FIT are checked;
neither U-Boot compatibility nor signature authenticity is established.
"""
import argparse
import pathlib
import sys
import tarfile

from verify_images import KERNEL_LIMIT, ROOT_LIMIT
from xr30_image import inspect_image

TARGET_ALIASES = {
    'cmcc,rax3000m-emmc': 'rax3000m-emmc',
    'cmcc,xr30-emmc': 'xr30-emmc',
}


def load_audit(path):
    lines = path.read_text(errors='replace').splitlines()
    fields = [x.split('|') for x in lines if x.startswith('XR30_')]
    if fields.count(['XR30_AUDIT_COMPLETE', 'YES']) != 1 or fields[-1] != ['XR30_AUDIT_COMPLETE', 'YES']:
        raise ValueError('Audit incomplete or invalid')
    boards = [x[1] for x in fields if x[0] == 'XR30_BOARD' and len(x) >= 2]
    if len(boards) != 1:
        raise ValueError('Expected one board in the audit')
    board = boards[0]
    parts = {}
    duplicates = set()
    for x in fields:
        if x[0] != 'XR30_PART':
            continue
        if len(x) != 4 or not x[2] or not x[3].isdecimal():
            raise ValueError('Invalid partition field in audit')
        if not x[1]:  # p6 data partition is normally unlabeled
            continue
        size = int(x[3])
        if x[1] in parts:
            duplicates.add(x[1])
        parts[x[1]] = (x[2], size)
    env = {x[1]: x[2] for x in fields if x[0] == 'XR30_BOOTENV' and len(x) >= 3}
    args = [x[1] for x in fields if x[0] == 'XR30_BOOTARGS' and len(x) == 2]
    if len(args) != 1:
        raise ValueError('Expected one kernel command line in the audit')
    bootargs = args[0]
    return board, parts, env, bootargs, duplicates


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--audit', required=True, type=pathlib.Path)
    ap.add_argument('--image', required=True, type=pathlib.Path)
    ap.add_argument('--target', choices=sorted(TARGET_ALIASES), required=True,
                    help='Target declared by your build .config (not what you wish device was)')
    args = ap.parse_args()
    errors = []
    warnings = []
    board, parts, env, bootargs, duplicates = load_audit(args.audit)
    entries = inspect_image(args.image, args.target)
    print('Verified image metadata:', entries['version'])
    print('Actual board:', board)
    print('Build target:', args.target)
    if board != args.target:
        errors.append('Running device board_name differs from build target: do NOT force-flash')
    if duplicates & {'kernel', 'rootfs'}:
        errors.append('Duplicate kernel/rootfs partition names; cannot select a unique destination')
    for image_part, partition, expected in [('kernel', 'kernel', ('mmcblk0p4', KERNEL_LIMIT)),
                                            ('root', 'rootfs', ('mmcblk0p5', ROOT_LIMIT))]:
        print(f'Image {image_part}: {entries[image_part]:,} bytes')
        if partition not in parts:
            errors.append(f'Missing GPT PARTLABEL={partition}')
            continue
        dev, capacity = parts[partition]
        print(f'GPT {partition} (/dev/{dev}): {capacity:,} bytes')
        if (dev, capacity) != expected:
            errors.append(f'{partition} differs from the verified XR30 partition or capacity')
    if {'production', 'kernel2', 'rootfs2'} & parts.keys() or env.get('dual_boot.current_slot') == '1':
        errors.append('Alternate slot detected; this is not the verified single kernel/rootfs layout')
    if [arg for arg in bootargs.split() if arg.startswith('root=')] != ['root=PARTLABEL=rootfs']:
        errors.append('Running root must be unambiguously identified as PARTLABEL=rootfs')
    warnings += [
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
