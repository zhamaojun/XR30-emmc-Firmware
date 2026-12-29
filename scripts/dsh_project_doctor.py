#!/usr/bin/env python3
"""Offline-only static checks for the DSH handoff overlay (NOT a build or flash test)."""
from pathlib import Path
import sys
import re

root = Path(__file__).resolve().parents[1]
errors = []

required = [
    'AGENTS.md', 'README-DSH.md', 'README-CUSTOM.md',
    'docs/DSH_HANDOFF.md', 'docs/DSH_TASKS.md', 'docs/DSH_START_PROMPT.md',
    'docs/verified-device-layout.md',
    '.github/workflows/build-xr30-custom.yml',
    '.github/workflows/build-xr30-2512.yml', 'configs/xr30-2512-mtk.config',
    'scripts/build_2512.sh', 'scripts/xr30_2512.py', 'scripts/xr30_image.py',
    'scripts/inspect_2512.py', 'scripts/preflight_2512.py', 'tests/test_xr30_2512.py', 'docs/XR30_2512.md',
    'scripts/tuning_2512.py', 'configs/xr30-2512/openclash.sh', 'configs/xr30-2512/xr30.js',
    'tests/test_tuning_2512.py', 'tests/xr30_2512_ui.js', 'scripts/install_2512_deps.sh',
    'scripts/configure.py', 'scripts/custom_prepare.sh', 'scripts/patch_led.py',
    'scripts/patch_xr30_target.py',
    'scripts/firmware_preflight.py', 'scripts/verify_images.py',
    'configs/rax3000z-emmc.config', 'mt7981-cmcc-xr30-emmc.dtsi',
    # In-tree LuCI package: Lua/CBI Tailscale page for the Lua LuCI in 21.02.
    'packages/luci-app-tailscale-lite/Makefile',
    'packages/luci-app-tailscale-lite/luasrc/controller/tailscale.lua',
    'packages/luci-app-tailscale-lite/luasrc/model/cbi/tailscale/status.lua',
    'packages/luci-app-tailscale-lite/root/usr/share/rpcd/acl.d/luci-app-tailscale-lite.json',
    'packages/luci-app-tailscale-lite/root/etc/uci-defaults/90-luci-app-tailscale-lite',
    # Reversible latency tuning (SQM/CAKE defaults + sysctl block).
    'packages/xr30-network-tuning/Makefile',
    'packages/xr30-network-tuning/files/etc/uci-defaults/99-xr30-network-tuning',
    'packages/xr30-network-tuning/files/etc/uci-defaults/97-xr30-hardware-offload',
]
for name in required:
    if not (root / name).is_file():
        errors.append(f'Missing: {name} (original author repository may not have been merged)')

# The in-tree Tailscale page exists because upstream luci-app-tailscale is
# JS-view based and needs LuCI 22.03+. Shipping any .js there would silently
# produce a blank page on this 21.02 firmware.
in_tree_luci = root / 'packages/luci-app-tailscale-lite'
if in_tree_luci.is_dir():
    stray_js = sorted(p.name for p in in_tree_luci.rglob('*.js'))
    if stray_js:
        errors.append('luci-app-tailscale-lite must stay Lua-only; found: ' + ', '.join(stray_js))

# Third-party sources must be pinned by full commit SHA, not a branch head.
prep = root / 'scripts/custom_prepare.sh'
if prep.is_file():
    prep_text = prep.read_text(encoding='utf-8', errors='replace')
    if not re.search(r"KENZOK8_SHA='[0-9a-f]{40}'", prep_text):
        errors.append('custom_prepare.sh must pin the kenzok8 revision with a full 40-char SHA')
    if 'codeload.github.com' not in prep_text:
        errors.append('custom_prepare.sh should fetch pinned sources via codeload tarball')

cfg = root / 'configs/rax3000z-emmc.config'
if cfg.exists():
    t = cfg.read_text(encoding='utf-8', errors='replace')
    if 'CONFIG_TARGET_mediatek_mt7981_DEVICE_cmcc_rax3000m-emmc=y' not in t:
        errors.append('Wrong original config: cmcc_rax3000m-emmc target not enabled')

legacy = root / 'mt7981-cmcc-xr30-emmc.dtsi'
if legacy.exists():
    s = legacy.read_text(encoding='utf-8', errors='replace')
    if 'gpios = <&pio 34 GPIO_ACTIVE_LOW>;' not in s:
        errors.append('Missing XR30 white LED GPIO34 in author DTSI')

workflow = root / '.github/workflows/build-xr30-custom.yml'
if workflow.exists():
    y = workflow.read_text(encoding='utf-8')
    for expected in ['scripts/configure.py', 'scripts/patch_xr30_target.py', 'make download', 'make -j',
                     'baseline', 'performance', 'full',
                     'Apply XR30 target patches',
                     'Apply default LAN IP (fail-closed)',
                     'Verify third-party and in-tree package sources',
                     'kenzok8-source-sha.txt']:
        if expected not in y:
            errors.append('Workflow missing expected step: ' + expected)
    # The legacy LED patch must not be wired into the build any more; the
    # native target owns the LEDs. Keeping it unused is fine (rollback path).
    if 'scripts/patch_led.py' in y:
        errors.append('Workflow still invokes the legacy LED patch; native target should own LEDs')
    # Check no unintentional firmware flash on the CI runner.
    if re.search(r'(?m)^\s*run:\s*(?:ssh|sysupgrade|mtd\s+write)', y):
        errors.append('Suspicious flash-like workflow step')

port = root / '.github/workflows/build-xr30-2512.yml'
if port.is_file():
    y = port.read_text(encoding='utf-8')
    for expected in ['workflow_dispatch:', 'contents: read', 'needs: baseline', 'needs: performance',
                     'bash scripts/build_2512.sh', "default: '192.168.88.1'", 'work/evidence/', 'work/review/']:
        if expected not in y:
            errors.append('25.12.7 workflow missing: ' + expected)
    if re.search(r'(?m)^\s*(?:push|pull_request(?:_target)?|schedule):|contents: write|@(?:main|master)\b', y):
        errors.append('25.12.7 must remain manual, read-only and pinned')

for name in ['scripts/xr30_2512.py', 'scripts/xr30_image.py', 'scripts/inspect_2512.py', 'scripts/preflight_2512.py',
             'scripts/tuning_2512.py', 'tests/test_tuning_2512.py',
             'scripts/configure.py', 'scripts/patch_led.py', 'scripts/patch_xr30_target.py',
             'scripts/firmware_preflight.py', 'scripts/verify_images.py']:
    p=root/name
    if p.is_file():
        try:
            compile(p.read_bytes(), str(p), 'exec')
        except SyntaxError as exc:
            errors.append(f'Python syntax problem in {name}: {exc}')

if errors:
    for line in errors: print('FAIL:', line)
    print('Doctor: FAIL. Resolve the reported project checks before building.')
    sys.exit(1)
print('PASS: 21.02 and 25.12.7 files, Python syntax, target/LED and workflow markers checked statically.')
print('NOT checked: Linux dependency resolution, actual GitHub Actions build, images, router or flash.')
