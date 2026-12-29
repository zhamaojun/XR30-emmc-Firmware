#!/usr/bin/env python3
"""Offline artifact gate for a single 25.12.7 build. Never execute image contents."""
import argparse
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile

from verify_images import sha256, KERNEL_LIMIT, ROOT_LIMIT
from xr30_image import NATIVE, inspect_image
import xr30_2512 as x
import tuning_2512 as tuning
from xr30_2512 import require

DEVICE_ID = 'cmcc_xr30-emmc'
MENUS = {
    'luci-app-tailscale-community': ('admin/services/tailscale', 'tailscale'),
    'luci-app-adguardhome': ('admin/services/adguardhome', 'adguardhome/config'),
    'luci-app-diskman': ('admin/system/diskman', 'diskman/overview'),
}
HASHES = {
    x.PLATFORM: x.AUDITED[x.BOARD_FILES + x.PLATFORM],
    'lib/upgrade/emmc.sh': x.AUDITED['package/base-files/files/lib/upgrade/emmc.sh'],
    'etc/board.d/02_network': x.AUDITED[x.BOARD_FILES + 'etc/board.d/02_network'],
    x.ETHADDR_INIT: x.AUDITED['target/linux/mediatek/base-files/' + x.ETHADDR_INIT],
    'etc/uci-defaults/30_uboot-envtools': x.AUDITED['package/boot/uboot-tools/uboot-envtools/files/mediatek_filogic'],
    'etc/wireless/l1profile.dat': x.AUDITED[x.L1],
    'etc/wireless/mediatek/mt7981-sku.dat': 'c8b469706ba0c7c0a91bccf54d719274a186c23798daa9cf9365f44870659777',
    'etc/wireless/mediatek/mt7981-sku-bf.dat': 'bc9067a59728b28bd55e0324516b5bc401afb648380147402553140600969b17',
    # The MTK package ships these two generic files even in flash mode. They
    # are not the per-unit factory contents. Never substitute another board's.
    'lib/firmware/MT7981_iPAiLNA_EEPROM.bin': 'c514e62b1d9c4d5992ddfb43fb11fb70a5e7c1e0d5277b5c5af802939de2d89a',
    'lib/firmware/MT7981_ePAeLNA_EEPROM.bin': '97238e2228897a7388370604cbe7175e0bfa0cc35f562b64330b12c1aaeeb751',
    'lib/firmware/7981_WOCPU0_RAM_CODE_release.bin': '4690080d0dcb9b62feca0ab0ed61da32e9af175152e5448f40d9b7665f7feb81',
    'etc/hotplug.d/iface/99-hnat-detect': '087590e4eade6ed9229d76d9092799e17ab5d6ecc1a24dec1e796b992831824f',
    'etc/uci-defaults/99-hnat-detect': 'd4bd807001b5aac8a0980ef758764e8e7cbe00ed178be9fabdb9d474b3ff19ec',
    'etc/init.d/turboacc': '10c88b3ad71d5a407102bddb36dfc228e4b005822c0c4915a5d0a685e92a7332',
    'etc/uci-defaults/turboacc': '01b87dfca0a0eaaf6948c389f5c8c894129bc0ff82a61112960791821c47ce57',
    'lib/wifi/mtwifi.uc': 'b0d71d12f7e693c96cce08ebdf9e967e546f7732e747453ee211b4a334796dc6',
    'lib/netifd/wireless/mtwifi.sh': x.AUDITED[x.WIFI + 'lib/netifd/wireless/mtwifi.sh'],
    x.WIFI_CONVERTER: '8f4efb6a73b6173bdae96e12ae8bc9882a45a5ee780d0537b63b2e6b66a93283',
    x.WIFI_SETUP: '944027587e03434e32d18c80badbd883837cf619c13b736aa785d18e4f982aac',
    x.WIFI_SCHEMA: '4f630a94d78e3ad22823aec68fc3109f7bbf24647a0ecbc89b0d1169d8f45928',
    'etc/wireless/mediatek/mt7981.dbdc.b0.dat': '810a32d431c912af5f404b927fc60efad24f371e3bb6a613d42ada18aa8702df',
    'etc/wireless/mediatek/mt7981.dbdc.b1.dat': 'e26cdf25b0972236edc230fa21ce4499e3da3fcfa4c099e8f2843107545b126e',
    **{'lib/firmware/' + f: digest for f, digest in x.RADIO_FW.items()},
}
FULL_HASHES = {
    'etc/config/ttyd': '1963ea01a8ce7c94fd6353855fb43cca94e9d9e7894531207cf123a6608fe832',
    'etc/config/tailscale': 'f3ab1a4e582a482d7884dcbafbdb9356e5f76aea337f00afb9e73c4b179cfb11',
    'etc/init.d/tailscale': 'ac5cf504b2eed19da15c1512b8566eb381460543ccaa3dafe9e67a7ecf5fe5ca',
    'etc/config/adguardhome': 'c24f8cacee5dc9ea9dd12c03616584214679752cb8b2246d952461c684cc2619',
}


def regular(root, name):
    p = root / name
    require(p.resolve() == root.resolve() / name and p.is_file() and p.stat().st_size > 0,
            f'missing, empty or linked file: {name}')
    return p


def text(root, name):
    return regular(root, name).read_text(encoding='utf-8')


def check_lan(root, lan):
    opts = x.options(lan)
    board = text(root, 'etc/board.d/99-lan-ip').splitlines()
    preinit = text(root, 'lib/preinit/00_preinit.conf').splitlines()
    for key in ('ip', 'netmask', 'broadcast'):
        value = opts['TARGET_PREINIT_' + key.upper()]
        require([s for s in preinit if s.startswith('pi_' + key + '=')] == [f'pi_{key}={value}'],
                f'preinit {key} mismatch')
        if key != 'broadcast':
            prefix = 'json_add_string ' + ('ipaddr' if key == 'ip' else key) + ' '
            require([s for s in board if s.startswith(prefix)] == [prefix + value], f'LAN {key} mismatch')
    require('json_select lan' in board and 'board_config_flush' in board, 'LAN update missing')


def check_menu(root, pkg):
    route, view = MENUS[pkg]
    menu = json.loads(text(root, f'usr/share/luci/menu.d/{pkg}.json'))
    acl = json.loads(text(root, f'usr/share/rpcd/acl.d/{pkg}.json'))
    item = menu.get(route, {})
    action = item.get('action', {})
    require(action.get('type') == 'view' and action.get('path') == view and not item.get('hidden')
            and acl.get(pkg) and all(key in acl for key in item.get('depends', {}).get('acl', [])),
            f'incomplete menu or ACL: {pkg}')
    read = acl[pkg].get('read', {})
    write = acl[pkg].get('write', {})
    if pkg == 'luci-app-tailscale-community':
        for role, methods in [(read, {'get_status', 'get_settings', 'get_subroutes'}),
                              (write, {'do_login', 'do_logout', 'set_settings'})]:
            require(methods <= set(role.get('ubus', {}).get('tailscale', [])), 'Tailscale ACL incomplete')
    elif pkg == 'luci-app-adguardhome':
        require('list' in read.get('ubus', {}).get('service', []) and
                all('adguardhome' in role.get('uci', []) for role in (read, write)),
                'AdGuard Home status or settings ACL incomplete')
    elif pkg == 'luci-app-diskman':
        require(read.get('ubus', {}).get('luci.diskman'), 'DiskMan status ACL missing')
    regular(root, f'www/luci-static/resources/view/{view}.js')


def check_off(text_value, key, label):
    values = re.findall(rf'''(?m)^\s*option\s+{key}\s+['"]?([^'"\s#]+)''', text_value)
    require(values and all(v in ('0', 'off', 'false') for v in values), f'{label} {key} must be off')


def check_apk(db, versions):
    entries = re.findall(r'^P:([^\n]+)\nV:([^\n]+)$', db, re.M)
    require(len(entries) == len(re.findall('^P:', db, re.M)) == len(versions) and dict(entries) == versions,
            'SquashFS APK packages differ from the build manifest')
    # Same kernel release is insufficient: the OpenWrt ABI suffix must agree
    # with this image's kernel package, not with a reference build's .config.
    expected = 'kernel=' + versions['kernel']
    for record in db.strip().split('\n\n'):
        names = re.findall(r'^P:(.+)$', record, re.M)
        require(len(names) == 1, 'malformed APK package record')
        if names[0].startswith('kmod-'):
            deps = [token for line in re.findall(r'^D:(.*)$', record, re.M) for token in line.split()]
            require([d for d in deps if re.match(r'^kernel(?:$|[=~<>])', d)] == [expected],
                    f'kernel ABI dependency mismatch: {names[0]}')


def check_init_scripts(root):
    for folder in ('etc/uci-defaults', 'etc/hotplug.d/block'):
        for p in (root / folder).rglob('*'):
            require(not p.is_symlink(), f'unreviewed startup symlink: {p.name}')
            if p.is_file() and p.stat().st_size:
                rel = p.relative_to(root)
                script = regular(root, rel).read_bytes()
                # Upstream's ethaddr script is a pinned switch for other boards, not XR30.
                if rel.as_posix() == x.ETHADDR_INIT and sha256(p) == HASHES[x.ETHADDR_INIT]:
                    continue
                require(not re.search(rb'mmcblk\dp6|\b(?:mkfs[.\w-]*|sgdisk|sfdisk|parted|ubiformat|'
                                      rb'fw_setenv|blkdiscard|wipefs)\s+|\bdd\b[^\n]*\bof=/dev/', script),
                        f'review disk/environment initialization in {p.name}')


def check_store(root):
    for name in ('usr/lib/lua/luci/controller/store.lua', 'www/luci-static/istore/index.js',
                 'usr/libexec/taskd', 'usr/libexec/tar-gnu', 'usr/libexec/xz-lzmautils',
                 'etc/apk/keys/istore.pem', 'etc/apk/repositories.d/compat.list'):
        regular(root, name)
    require(text(root, 'etc/.app_store.version').strip() == '0.2.1-r1', 'iStore version mismatch')


APPLICATION_HASHES = {
    **tuning.PATCHED,
    'usr/share/openclash/uci.sh': tuning.UCI_SHA,
    'etc/init.d/vnstat': tuning.VNSTAT_INIT_SHA,
    'etc/init.d/dnsmasq': '610f043921f86083ef8e28f34acc2f853145469c6ae4f2994670916bb4062a7f',
    'etc/config/dhcp': 'a3ab720d8cd674dced9d6c22963a900e700480d9e666285c52c0cf0a418ba5bb',
    'etc/config/smartdns': '2154e5670096b6f0190acbc8da3b95963b2a90bdc56b3c5fbf00e52ce652793b',
    'etc/config/sqm': '60e04dc9ff768497b602b478a55e860915b46c3751c0d994dfc2ffc69f58df64',
}


def check_application_links(root):
    for name in (tuning.INIT, tuning.YAML, tuning.DOMAIN, tuning.WATCHDOG, 'etc/init.d/vnstat', 'etc/init.d/dnsmasq'):
        require(regular(root, name).stat().st_mode & 0o111, f'not executable: {name}')
    for link in ('S99openclash', 'K15openclash', 'S60vnstat', 'S19dnsmasq'):
        path = root / 'etc/rc.d' / link
        require(path.is_symlink() and path.readlink() == Path('../init.d') / link[3:], f'bad rc.d link: {link}')


def check_applications(root, profile):
    """Inspect only: no service actions, UCI calls or execution of image files."""
    require(profile in x.PROFILES, 'unknown application profile')
    active = {pkg: 'www/' + view for pkg, view, _ in tuning.views(profile)}
    excluded = ['www/' + view for pkg, view, _ in tuning.views('full') if pkg not in active]
    if profile == 'baseline':
        excluded += [tuning.HELPER, tuning.INIT, 'etc/config/vnstat']
    for name in excluded:
        require(not (root / name).exists() and not (root / name).is_symlink(), f'unexpected application: {name}')
    if not active:
        return {}
    hashes = APPLICATION_HASHES.copy()
    for name, digest in hashes.items():
        require(sha256(regular(root, name)) == digest, f'application file drift: {name}')
    check_application_links(root)
    for name, expected in [('etc/config/vnstat', tuning.VNSTAT), (tuning.HELPER, tuning.asset('xr30.js'))]:
        require(regular(root, name).read_bytes() == expected.encode(), f'application file drift: {name}')
        hashes[name] = sha256(root / name)
    for package, name in active.items():
        # jsmin runs on htdocs, not the standalone helper in files/.
        js = text(root, name)
        compact = re.sub(r'\s+', '', js)
        call = re.sub(r'\s+', '', tuning.view_call(package, profile))
        require(js.count("'require xr30';") == 1 and compact.count(call) == 1
                and js.index("'require xr30';") < js.find('return view.extend('), f'LuCI hook missing: {name}')
        tuning.check_js(js)
        hashes[name] = sha256(root / name)
    return hashes


def check_root(root, profile, lan, bundle, versions):
    check_apk(text(root, 'lib/apk/db/installed'), versions)
    check_lan(root, lan)
    hashes = HASHES | FULL_HASHES if profile == 'full' else HASHES
    for name, digest in hashes.items():
        require(sha256(regular(root, name)) == digest, f'file drift: {name}')
    for folder in ('lib/firmware', 'etc/wireless'):
        for path in (root / folder).rglob('*'):
            if 'eeprom' in path.name.lower():
                require(path.relative_to(root).as_posix() in HASHES, 'unexpected calibration file')
    for module in ('mt_wifi', 'mtk_warp', 'mtk_warp_proxy', 'conninfra', 'mtkhnat'):
        regular(root, f'lib/modules/6.12.122/{module}.ko')
    for name in ('usr/share/luci-app-mtwifi-cfg/wireless-mtk.js', 'etc/uci-defaults/luci-app-mtwifi-cfg.default',
                 'usr/share/luci-app-mtwifi-cfg/luci-mod-status.json', 'sbin/wifi'):
        regular(root, name)
    require(not (root / 'etc/rc.button/wps').is_file(), 'generic WPS button handler present')
    for name in ('etc/config/wireless', 'etc/config/network'):
        require(not (root / name).exists() or not text(root, name).strip(), f'unexpected preset: {name}')
    require(text(root, 'etc/config/turboacc') == x.TURBO, 'unexpected acceleration defaults')
    check_off(text(root, 'etc/config/eqos'), 'enabled', 'eQoS')
    fw = text(root, 'etc/config/firewall')
    for key in ('fullcone', 'brcmfullcone', 'fullcone4', 'fullcone6'):
        check_off(fw, key, 'fw4')
    require(not re.search(r'''(?m)^\s*option\s+flow_offloading(?:_hw)?\s+['"]?(?:1|true|on)''', fw),
            'generic flow offload alongside HNAT')
    starts = {p.name[3:] for p in (root / 'etc/rc.d').glob('S[0-9][0-9]*')}
    require('turboacc' in starts and not starts.intersection(x.OFF.split()), 'unexpected rc.d defaults')
    check_init_scripts(root)
    if profile != 'baseline':
        regular(root, 'etc/init.d/smartdns')
        for name, key in [('openclash', 'enable'), ('upnpd', 'enabled'), ('sqm', 'enabled')]:
            check_off(text(root, 'etc/config/' + name), key, name)
    if profile == 'full':
        require('tailscale' in starts, 'LuCI requires the unpaired Tailscale daemon')
        check_store(root)
        for pkg in MENUS:
            check_menu(root, pkg)
        for name in ('usr/share/rpcd/ucode/tailscale.uc', 'usr/share/rpcd/ucode/luci.diskman',
                     'usr/sbin/smartctl', 'usr/sbin/tailscaled', 'usr/bin/AdGuardHome',
                     'etc/config/adguardhome', 'etc/init.d/adguardhome', 'etc/init.d/tailscale'):
            regular(root, name)
        cli = root / 'usr/sbin/tailscale'
        require(cli.is_symlink() and cli.resolve() == root.resolve() / 'usr/sbin/tailscaled', 'bad Tailscale CLI')
        for name in ('etc/tailscale/tailscaled.state', 'etc/adguardhome.yaml', 'etc/adguardhome/adguardhome.yaml'):
            require(not (root / name).exists() and not (root / name).is_symlink(), f'unexpected service state: {name}')
        require(text(root, 'etc/config/fstab') == x.FSTAB, 'unexpected mount defaults')
    if bundle:
        core = regular(root, x.CORE_PATH)
        require(profile != 'baseline' and core.stat().st_mode & 0o111 and sha256(core) == x.CORE_ELF_SHA,
                'wrong bundled Mihomo binary')
    else:
        core = root / x.CORE_PATH
        require(not core.exists() and not core.is_symlink(), 'unexpected Mihomo binary')
    return check_applications(root, profile)


def check_index(index, image, digest, kernel):
    require(index['target'] == 'mediatek/filogic' and index['arch_packages'] == 'aarch64_cortex-a53'
            and index['version_number'] == '25.12.7' and index['linux_kernel']['version'] == '6.12.122'
            and set(index['profiles']) == {DEVICE_ID}, 'profiles.json build identity mismatch')
    linux = index['linux_kernel']
    require(re.fullmatch(r'[0-9a-f]{32}', linux['vermagic']) and
            kernel == f"{linux['version']}~{linux['vermagic']}-r{linux['release']}",
            'profiles.json kernel ABI mismatch')
    device = index['profiles'][DEVICE_ID]
    entries = device['images']
    require(device['supported_devices'] == [NATIVE] and len(entries) == 1
            and entries[0]['type'] == 'sysupgrade' and entries[0]['name'] == image.name
            and entries[0]['size'] == image.stat().st_size and entries[0]['sha256'] == digest,
            'profiles.json archive mismatch')


def inspect(src, profile, lan, bundle):
    evidence = src.parent / 'evidence'
    out = src / 'bin/targets/mediatek/filogic'
    selected = text(src, '.config')
    x.check_config(selected, profile, lan, resolved=True)
    require(x.check_driver_options(selected) == json.loads(text(evidence, 'driver-options.json')),
            'driver options changed during compilation')
    images, manifests = list(out.glob('*sysupgrade*.bin')), list(out.glob('*.manifest'))
    require(len(images) == len(manifests) == 1, 'expected one image and one manifest')
    image = regular(out, images[0].name)
    for name in (manifests[0].name, 'profiles.json', 'sha256sums', 'feeds.buildinfo',
                 'version.buildinfo', 'config.buildinfo'):
        shutil.copyfile(regular(out, name), evidence / name)
    versions = x.check_manifest(text(evidence, manifests[0].name), profile)
    digest = sha256(image)
    check_index(json.loads(text(evidence, 'profiles.json')), image, digest, versions['kernel'])
    sums = [s.split() for s in text(evidence, 'sha256sums').splitlines()]
    require([v[0] for v in sums if len(v) == 2 and v[1].lstrip('*').removeprefix('./') == image.name]
            == [digest], 'sha256sums mismatch')
    with tempfile.TemporaryDirectory(dir=src.parent) as tmp:
        squash, root = Path(tmp) / 'root.squashfs', Path(tmp) / 'fs'
        info = inspect_image(image, NATIVE, require_2512=True, root_out=squash)
        # Select ordinary directories only; do not try to create /dev/console as root.
        subprocess.run(['unsquashfs', '-no-progress', '-no-xattrs', '-strict-errors', '-d', root,
                        squash, 'bin', 'sbin', 'etc', 'lib', 'usr', 'www'], check=True)
        apps = check_root(root, profile, lan, bundle, versions)
    report = dict(info, profile=profile, lan=lan, bundled_core=bundle, packages=len(versions),
                  kernel_package=versions['kernel'], kmods=sum(p.startswith('kmod-') for p in versions),
                  file=image.name, sha256=digest, bytes=image.stat().st_size,
                  p4_free=KERNEL_LIMIT - info['kernel'], p5_free=ROOT_LIMIT - info['root'],
                  status='offline checks passed; hardware and bootloader untested')
    if apps:
        report['application_sha256'] = apps
    output = json.dumps(report, indent=2) + '\n'
    (evidence / 'image-inventory.json').write_text(output)
    print(output)
    review = src.parent / 'review'
    review.mkdir()
    shutil.copyfile(image, review / image.name)
    require(sha256(review / image.name) == digest, 'staged archive differs')
    (review / 'SHA256SUMS').write_text(f'{digest}  {image.name}\n')
    (review / 'image-inventory.json').write_text(output)


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('src', type=Path)
    ap.add_argument('profile', choices=x.PROFILES)
    ap.add_argument('lan')
    ap.add_argument('--bundle-core', action='store_true')
    args = ap.parse_args()
    try:
        inspect(args.src, args.profile, args.lan, args.bundle_core)
    except (KeyError, OSError, ValueError, tarfile.TarError, subprocess.SubprocessError) as exc:
        sys.exit(f'ERROR: {exc}')
