#!/usr/bin/env python3
"""Single-device, clean-checkout overlay for the pinned 25.12.7 port."""
import argparse
import gzip
import hashlib
import ipaddress
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

REPO = Path(__file__).resolve().parents[1]
SOURCE = ('shiyu1314/openwrt-source', '10a032bd64de5ace04cc28f8ad6300e4173352d0')
FEEDS = {
    'packages': '68f46d5b72031fee03fb43cce1ec09899c4e7dc2',
    'luci': '4574ce50db23612dffab7edd4ea2c3ac4bdc72c6',
    'routing': 'bfe1c696846e6c5bf69df97d155f639879cf9729',
    'telephony': 'c58ec5a6703966dcccb53d0919698c8aba3a9ef5',
    'video': '094bf58da6682f895255a35a84349a79dab4bf95',
}
# Copy only the named directories. In particular, do not run the reference DIY
# scripts or import their files/, signing material, package repositories or feeds.
EXTRAS = {
    'openclash': ('vernesong/OpenClash', 'e553e82e01c697aefbe1555261a503f425e00ccd',
                  ('luci-app-openclash',)),
    'diskman': ('shiyu1314/openwrt-feeds', 'f7d7c53adf459c75eaf8c088b22cc8a8c784ac8e',
                ('luci-app-diskman',)),
    'istore': ('linkease/istore', '326d21c5a9246f7828db4314349fb2483faf10b0',
               ('luci/luci-app-store', 'luci/luci-lib-taskd', 'luci/luci-lib-xterm', 'luci/taskd')),
}
CORE = 'https://github.com/MetaCubeX/mihomo/releases/download/v1.19.36/mihomo-linux-arm64-v1.19.36.gz'
CORE_SHA = '8ded8c0519e8c10cecdc0e41f1317e798c47947f7337c91a562600ab3ce60925'
CORE_ELF_SHA = '12cbf5bb870769a50ca876c75220569ccb415e2aac1c2a0c23c289a1a5c778f5'
CORE_PATH = 'etc/openclash/core/clash_meta'
DEVICE = 'TARGET_mediatek_filogic_DEVICE_cmcc_xr30-emmc'
DEVICE_PROFILE = 'DEVICE_cmcc_xr30-emmc'
BASE = set('''luci-ssl-openssl luci-app-firewall luci-app-package-manager luci-mod-status
    firewall4 nftables-json dnsmasq-full ca-bundle curl ip-full tc-full
    kmod-mt_wifi kmod-conninfra kmod-warp wifi-dats mtwifi-cfg-ucode
    luci-app-mtwifi-cfg kmod-mediatek_hnat mtk-smp hnat-detect mtkhqos_util
    kmod-tcp-bbr luci-app-turboacc-mtk luci-app-eqos-mtk kmod-ifb
    f2fsck mkf2fs ethtool iperf3 htop ppp-mod-pppoe'''.split())
PERF = set('''luci-app-openclash luci-compat kmod-tun kmod-nft-tproxy kmod-inet-diag
    ruby ruby-yaml bash unzip smartdns luci-app-smartdns
    kmod-wireguard wireguard-tools luci-proto-wireguard
    luci-app-wol luci-app-upnp miniupnpd-nftables luci-app-sqm sqm-scripts
    kmod-sched-cake iptables-nft luci-app-vnstat2 vnstat2 vnstati2'''.split())
# Store selects tar, tar selects xz when TAR_XZ is on, but xz only *depends*
# on the xz-utils menu. Leave the selected packages implicit to test that chain.
STORE_DEPS = set('''tar xz libuci-lua mount-utils luci-lib-taskd luci-lib-xterm taskd
    script-utils coreutils coreutils-stty'''.split())
EXTRA = set('''tailscale luci-app-tailscale-community adguardhome luci-app-adguardhome
    luci-app-nlbwmon nlbwmon luci-app-store xz-utils luci-app-diskman parted blkid smartmontools
    block-mount luci-app-ttyd ttyd luci-app-watchcat watchcat'''.split())
PROFILES = {'baseline': BASE, 'performance': BASE | PERF, 'full': BASE | PERF | EXTRA}
EXCLUDE = set('''dnsmasq ip-tiny tc-tiny tc-bpf nftables-nojson firewall iptables-zz-legacy
    miniupnpd-iptables mtwifi-cfg kmod-mt7915e kmod-mt7981-firmware wifi-profile
    docker dockerd containerd luci-app-dockerman automount blockd irqbalance luci-app-eqos
    luci-app-turboacc luci-app-tailscale-lite luci-app-passwall my-default-settings
    luci-app-attendedsysupgrade luci-ssl libustream-mbedtls libustream-wolfssl'''.split())
# Disabled via prepare_rootfs() *before* rc.d is built, not by a late boot script.
OFF = 'adguardhome watchcat ttyd smartdns'
TURBO = """config turboacc 'config'
\toption fastpath 'mediatek_hnat'
\toption fastpath_mh_bind_rate '30'
\toption fastpath_mh_update_nfct '0'
\toption tcpcca 'bbr'
\toption fullcone '0'
"""
FSTAB = """config global
\toption anon_swap '0'
\toption anon_mount '0'
\toption auto_swap '0'
\toption auto_mount '0'
\toption check_fs '0'
"""
DTS = 'target/linux/mediatek/dts/mt7981b-cmcc-xr30-emmc.dts'
PLATFORM = 'lib/upgrade/platform.sh'
BOARD_FILES = 'target/linux/mediatek/filogic/base-files/'
ETHADDR_INIT = 'etc/uci-defaults/99_fwenv-store-ethaddr.sh'
WIFI = 'package/mtk/applications/mtwifi-cfg-ucode/files/'
WIFI_SCHEMA = 'usr/share/schema/mtwifi/dat-defs.json'
WIFI_CONVERTER = 'usr/share/ucode/mtwifi/converter.uc'
WIFI_SETUP = 'usr/share/ucode/mtwifi/config.uc'
DAT_FILES = ('mt7981.dbdc.b0.dat', 'mt7981.dbdc.b1.dat')
FW_PATCH = 'package/network/config/firewall4/patches/999-01-firewall4-add-fullcone-support.patch'
FW_BCM_PATCH = 'package/network/config/firewall4/patches/999-02-firewall4-add-bcm-fullconenat-support.patch'
L1 = 'package/mtk/drivers/wifi-profile/files/mt7981/l1profile.dat'
RADIO_FW = {
    '7981_WACPU_RAM_CODE_release.bin': '0284e9639ddf861392562b0c68bc9830f0dd819a677728966148afaf6bb7e766',
    'WIFI_RAM_CODE_MT7981.bin': '4066ca3118a0b550dbd7d36aa9bd33725a1a2fc4dfb569ae806cc90ee8a1e2e3',
    'mt7981_patch_e1_hdr.bin': '44d78cb3c8a5b51a7f2647b249eb109e773e1b7c4aa580ecfc54a6c1beeb1d65',
}
# Includes first-match eMMC dispatch, LAN1-3/eth1, and the unchanged board GPIOs.
AUDITED = {
    'package/mtk/drivers/mt_wifi/Makefile': '2dbbc55ad35ded8e50e73b456ed8289dd668fb272d68f22391f543cac6c2acf6',
    'package/mtk/drivers/mt_wifi/config.in': '4b7fe6a0c3d5c5169aaafb1111f40f15f9d1e47bf43aed3d68fde8bbf8ec0d9c',
    FW_PATCH: '26c12cabe4825cf426ea6957911794571047e684f37a45044800cffef28dd60a',
    FW_BCM_PATCH: 'e85f8dd420e8b49c889651977e920d2644438254480850461f08a3e6ce41af8a',
    DTS: '60b6d5226cfd6752b30d720e292576748732038aa88ed4e68230255139604472',
    DTS.replace('-emmc.dts', '.dtsi'): '3978f421d4acd6baba42d0673e5e177cb6d22605de7e7ccaa11961151665d4eb',
    BOARD_FILES + PLATFORM: '545c283126237a0fc526cac6e9d88bcf423bb3fd6f4b9da2bed4b01d4fa5588e',
    BOARD_FILES + 'etc/board.d/02_network': 'a6e5fe1dc81b23c72be7079d8fbc89bda818a17bd63948142e66bf46438839a2',
    'target/linux/mediatek/base-files/' + ETHADDR_INIT: '0635034dc8dbf9b230ea546eb7db9fa3d47954c6941d1124f1fd6b70f27db853',
    'package/boot/uboot-tools/uboot-envtools/files/mediatek_filogic': '87af4f6a577bf36e930647158c048a2c675ad2560aa30dae8d044d2117efc658',
    WIFI + 'lib/netifd/wireless/mtwifi.sh': '8a32e999ba4caa7624dea7e34a30f50822cd4b965a2bb1875d3128647237e761',
    WIFI + 'lib/wifi/mtwifi.uc': '0267ce65a2b2e7ebe0235f73d2b0f269236570fff2e680f74f3b81651ad7f36c',
    WIFI + WIFI_SCHEMA: 'e402e45ed1fee36b404ccfa11b625e6297b886703dc4e146b5ad77a3c8fba58a',
    WIFI + WIFI_CONVERTER: 'ed47141b2769def53471a88109f05d6048fcd018124f9caf8b2a2926b39c2a52',
    WIFI + WIFI_SETUP: '79a8880974927ee973095bb68c67daef9b5ce5dd256a156a8918c1dfda311ed2',
    L1.replace('l1profile.dat', DAT_FILES[0]): '4c4dcb7ee8504c81bd1bd368579b35bcd96e324c35c50e800c18abc409333adc',
    L1.replace('l1profile.dat', DAT_FILES[1]): 'bebc3f7fc1a2e7edd8f1f5d4dc80d2b0ce3ee618c6394618431ce22afd972dea',
    L1: '95df1e74c00b91eb2b66f5544c7ca4b5c947762b52ecaffa4c43d803687a1c53',
    'package/base-files/files/lib/upgrade/emmc.sh': 'd4503632578285896b1e9ddaa64d12c163ebcf391cbd5399218d91b6333cd1f6',
    **{'package/mtk/drivers/mt_wifi/files/mt7981-fw-20261117/' + f: h for f, h in RADIO_FW.items()},
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def lan_address(text):
    ip = ipaddress.IPv4Address(text)
    networks = ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16')
    require(any(ip in ipaddress.ip_network(n) for n in networks) and int(ip) % 256 not in (0, 255),
            'LAN must be an RFC1918 /24 host address')
    return ip


def options(lan):
    ip = lan_address(lan)
    broadcast = ipaddress.ip_interface(f'{ip}/24').network.broadcast_address
    opts = dict.fromkeys(('TARGET_mediatek', 'TARGET_mediatek_filogic', DEVICE,
                          'TARGET_ROOTFS_SQUASHFS', 'USE_APK', 'LUCI_LANG_zh_Hans', 'JSON_OVERVIEW_IMAGE_INFO',
                          'IMAGEOPT', 'PREINITOPT', 'TARGET_DEFAULT_LAN_IP_FROM_PREINIT',
                          'PACKAGE_dnsmasq_full_nftset', 'WIFI_SCRIPTS_UCODE',
                          'WIFI_SCRIPTS_WPS_BUTTON_DISABLED'), 'y')
    opts.update(TARGET_PREINIT_IP=f'"{ip}"', TARGET_PREINIT_NETMASK='"255.255.255.0"',
                TARGET_PREINIT_BROADCAST=f'"{broadcast}"')
    return opts


def forbidden(profile):
    return EXCLUDE | ((PERF | EXTRA) - PROFILES[profile])


def driver_fragment():
    return (REPO / 'configs/xr30-2512-mtk.config').read_text(encoding='utf-8')


def config(profile, lan):
    driver = driver_fragment()
    lines = [f'CONFIG_{k}={v}' for k, v in options(lan).items()]
    lines += ['# CONFIG_TARGET_MULTI_PROFILE is not set', '# CONFIG_TARGET_ROOTFS_EXT4FS is not set',
              '# CONFIG_TARGET_ROOTFS_INITRAMFS is not set', driver]
    lines += [f'CONFIG_PACKAGE_{p}=y' for p in sorted(PROFILES[profile])]
    lines += [f'# CONFIG_PACKAGE_{p} is not set' for p in sorted(forbidden(profile))]
    if profile != 'baseline':
        # Ruby/YAML scripts do not need a JIT. Avoid the optional rust/host build.
        lines.append('# CONFIG_RUBY_ENABLE_YJIT is not set')
    return '\n'.join(lines) + '\n'


def check_packages(enabled, profile, *, resolved=True):
    required = PROFILES[profile]
    if resolved and profile == 'full':
        required = required | STORE_DEPS
    missing = sorted(required - enabled)
    # APK adds the ABI number to libustream package names.
    wrong = sorted((forbidden(profile) & enabled) | {
        p for p in enabled if re.fullmatch(r'libustream-(?:wolfssl|mbedtls)\d+', p)})
    require(not missing and not wrong, f'{profile}: missing={missing}, forbidden={wrong}')


def check_driver_options(text):
    """Compare the entire resolved MT7981 feature set, not just past compiler errors."""
    # Match active options exactly. Kconfig can omit disabled hidden children.
    pattern = r'^CONFIG_((?:MTK|CONNINFRA|WARP|WED)_\w+|first_card\w*)=(.+)$'
    expected = dict(re.findall(pattern, driver_fragment(), re.M))
    assignments = re.findall(pattern, text, re.M)
    actual = dict(assignments)
    require(len(assignments) == len(actual), 'duplicate MT7981 option')
    drift = [f'{k}: expected {expected.get(k)}, got {actual.get(k)}'
             for k in sorted(actual.keys() | expected.keys()) if actual.get(k) != expected.get(k)]
    require(not drift, 'MT7981 resolved option drift: ' + '; '.join(drift))
    return actual


def check_config(text, profile, lan, *, resolved=False):
    entries = re.findall(r'^CONFIG_([^=\n]+)=(.+)$', text, re.M)
    flags = dict(entries)
    require(len(flags) == len(entries), 'duplicate Kconfig assignment')
    require({k for k, v in flags.items() if k.startswith('TARGET_mediatek_filogic_DEVICE_') and v == 'y'}
            == {DEVICE} and all(flags.get(name) != 'y' for name in (
                'TARGET_MULTI_PROFILE', 'TARGET_PER_DEVICE_ROOTFS', 'TARGET_ROOTFS_EXT4FS',
                'TARGET_ROOTFS_INITRAMFS')), 'wrong device, multi-profile or extra rootfs')
    required = options(lan)
    if resolved:
        # Generated by scripts/target-metadata.pl. These strings should be
        # derived by Kconfig, not forced by the input fragment.
        required.update(TARGET_PROFILE=f'"{DEVICE_PROFILE}"', TARGET_ARCH_PACKAGES='"aarch64_cortex-a53"')
    required.update(MTK_FIRST_IF_MT7981='y', MTK_CHIP_MT7981='y', MTK_FIRST_IF_EEPROM_FLASH='y',
                    MTK_FIRST_IF_IPAILNA='y', MTK_RTMP_FLASH_SUPPORT='y', MTK_RT_FIRST_IF_RF_OFFSET='0xc0000',
                    MTK_RT_FIRST_CARD_EEPROM='"flash"', MTK_MT_WIFI_FIRMWARE_PATH_MT7981='"mt7981-fw-20261117"',
                    MTK_WPA3_SUPPORT='y', MTK_DOT11W_PMF_SUPPORT='y', MTK_OWE_SUPPORT='y',
                    MTK_DOT11_HE_AX='y', MTK_FAST_NAT_SUPPORT='y', MTK_WLAN_HOOK='y',
                    MTK_CONNINFRA_APSOC_MT7981='y', MTK_MT_WIFI_DRIVER_VERSION_7673='y',
                    MTK_MT_WIFI_MT7981_20261117='y', MTK_WIFI_FW_BIN_LOAD='y',
                    MTK_WIFI_EAP_FEATURE='y', MTK_MGMT_TXPWR_CTRL='y',
                    MTK_ATE_SUPPORT='y', MTK_WLAN_SERVICE='y',
                    MTK_MAP_SUPPORT='y', MTK_INTERWORKING='y', MTK_DOT11K_RRM_SUPPORT='y',
                    MTK_MAP_R2_VER_SUPPORT='y', MTK_MAP_R3_VER_SUPPORT='y',
                    MTK_DOT11R_FT_SUPPORT='y', MTK_WNM_SUPPORT='y', MTK_OFFCHANNEL_SCAN_FEATURE='y',
                    MTK_DBDC_MODE='y', MTK_WARP_V2='y', WED_HW_RRO_SUPPORT='y',
                    WARP_VERSION='2', WARP_CHIPSET='"mt7981"', first_card_name='"MT7981"')
    for k, v in required.items():
        require(flags.get(k) == v, f'CONFIG_{k}: expected {v}, got {flags.get(k)}')
    for key in ['MTK_MT_WIFI', 'MTK_MT_AP_SUPPORT', 'MTK_WHNAT_SUPPORT']:
        require(flags.get(key) in ('y', 'm'), f'{key} missing')
    # Require explicit opt-outs in both the fragment and the resolved config.
    # Radiotap defaults to y even when the separate sniffer switch is off.
    disabled = set(re.findall(r'^# CONFIG_(\S+) is not set$', text, re.M))
    for key in ('MTK_PRE_CAL_TRX_SET1_SUPPORT', 'MTK_PRE_CAL_TRX_SET2_SUPPORT', 'MTK_RLM_CAL_CACHE_SUPPORT',
                'MTK_SNIFFER_SUPPORT', 'MTK_SNIFFER_RADIOTAP_SUPPORT', 'MTK_PCIE_ASPM_DYM_CTRL_SUPPORT'):
        require(key in disabled and key not in flags, f'CONFIG_{key}: expected explicit disable')
    if profile != 'baseline':
        require('RUBY_ENABLE_YJIT' in disabled and 'RUBY_ENABLE_YJIT' not in flags,
                'CONFIG_RUBY_ENABLE_YJIT: expected explicit disable')
    if resolved and profile == 'full':
        for key in ('PACKAGE_TAR_XZ', 'PACKAGE_TAR_GZIP'):
            require(flags.get(key) == 'y', f'CONFIG_{key}: missing GNU tar compression support')
    check_packages({k[8:] for k, v in flags.items() if k.startswith('PACKAGE_') and v == 'y'},
                   profile, resolved=resolved)


def check_manifest(text, profile):
    versions = {}
    for line in text.splitlines():
        name, sep, version = line.partition(' - ')
        require(sep and name and version and name not in versions, f'bad manifest entry: {line!r}')
        versions[name] = version
    check_packages(set(versions), profile)
    for name, version in versions.items():
        if name == 'kernel' or name.startswith('kmod-'):
            require(re.match(r'6\.12\.122(?:[.~-]|$)', version), f'unexpected kernel: {name} {version}')
    require('kernel' in versions, 'kernel missing from manifest')
    for pkg, version in {'kmod-mt_wifi': '6.12.122.7.6.7.3',
                         'kmod-conninfra': '6.12.122.20250408', 'kmod-warp': '6.12.122.20250408',
                         'tailscale': '1.106.4', 'adguardhome': '1.0.1', 'smartdns': '48.5',
                         'luci-app-openclash': '0.48.002', 'luci-app-diskman': '1.0.0',
                         'luci-app-store': '0.2.1'}.items():
        if pkg in PROFILES[profile]:
            require(versions[pkg].split('-')[0] == version, f'{pkg} version drift: {versions[pkg]}')
    return versions


def replace_once(text, before, after):
    require(text.count(before) == 1, f'expected a single anchor: {before!r}')
    return text.replace(before, after)


def openclash_recipe(text):
    # This package calls po2lmo directly, without including luci.mk. Mirror
    # luci.mk's build-time dependency instead of relying on make -j ordering.
    require('po2lmo $(po)' in text and 'PKG_BUILD_DEPENDS' not in text,
            'review OpenClash translation dependencies')
    anchor = 'include $(INCLUDE_DIR)/package.mk'
    return replace_once(text, anchor, 'PKG_BUILD_DEPENDS:=luci-base/host\n\n' + anchor)


def firewall_changes(root):
    # 999-02 uses the line added by 999-01 as context, not as an addition.
    first, second = root / FW_PATCH, root / FW_BCM_PATCH
    patch = first.read_text()
    for key in ('fullcone', 'fullcone4', 'fullcone6'):
        patch = replace_once(patch, f"\n+\toption {key} '1'\n", f"\n+\toption {key} '0'\n")
    bcm = replace_once(second.read_text(), "\n \toption fullcone '1'\n", "\n \toption fullcone '0'\n")
    require("\n+\toption brcmfullcone '0'\n" in bcm, 'unexpected brcmfullcone default')
    return {first: patch, second: bcm}


def radio_template(text):
    # DBDC can bring up ra0 briefly even when only the second band was requested.
    # Leave no usable default password or open fallback in either driver profile.
    for old, new in [('RadioOn=1', 'RadioOn=0'), ('AuthMode=OPEN', 'AuthMode=WPA2PSK'),
                     ('EncrypType=NONE', 'EncrypType=AES'), ('WPAPSK1=12345678', 'WPAPSK1=')]:
        text = replace_once(text, '\n' + old + '\n', '\n' + new + '\n')
    require('\nWscConfMode=0\n' in text, 'unexpected WPS default')
    return text


def radio_schema(text):
    schema = json.loads(text)
    require(schema['ENC_2_DAT']['psk2'] == ['WPA2PSK', 'AES'] and 'RadioOn' not in schema['REINSTALL_CFGS']
            and schema['VIF_CFGS_IDX']['WPAPSK'] == '12345678', 'unexpected MTK encryption/reload mapping')
    # RadioOn is not handled by quick settings. Reload after saving a new profile.
    schema['REINSTALL_CFGS'].append('RadioOn')
    schema['VIF_CFGS'].update(AuthMode='WPA2PSK', EncrypType='AES')
    schema['VIF_CFGS_IDX']['WPAPSK'] = ''
    return json.dumps(schema, indent='\t') + '\n'


def wireless_changes(root):
    wifi = root / WIFI / 'lib/wifi/mtwifi.uc'
    uc = replace_once(wifi.read_text(), '"type": "mtwifi",', '"type": "mtwifi",\n        "disabled": "1",')
    uc = replace_once(uc, '"encryption": "none"', '"disabled": "1",\n        "encryption": "psk2"')
    schema_file = root / WIFI / WIFI_SCHEMA
    converter = root / WIFI / WIFI_CONVERTER
    converted = replace_once(converter.read_text(), 'let dat = {};', 'let dat = { RadioOn: "0" };')
    converted = replace_once(converted, 'let c = iface.config;\n\t\tif (c.mode == "ap") {', '''let c = iface.config;
\t\tif (!c.disabled && (c.mode == "ap" || c.mode == "sta")) {
\t\t\tif (c.mode == "ap") {
\t\t\t\tlet enc = defs.ENC_2_DAT[c.encryption];
\t\t\t\tif (!enc || enc[0] == "OPEN")
\t\t\t\t\tdie("XR30: choose encryption before enabling an AP");
\t\t\t\tif (enc[0] != "OWE" && (!c.key || length(c.key) < 8 ||
\t\t\t\t    (length(c.key) > 63 && !match(c.key, /^[0-9a-fA-F]{64}$/))))
\t\t\t\t\tdie("XR30: invalid AP passphrase");
\t\t\t}
\t\t\tdat.RadioOn = "1";
\t\t}
\t\tif (c.mode == "ap") {''')
    converted = replace_once(converted, 'let enc_def = defs.ENC_2_DAT[c.encryption] || ["OPEN", "NONE"];',
                             'let enc_def = c.disabled ? defs.ENC_2_DAT.psk2 : defs.ENC_2_DAT[c.encryption];')
    setup = root / WIFI / WIFI_SETUP
    saved = replace_once(setup.read_text(),
                         '// If the write failed, bring the interfaces back using the existing DAT.\n'
                         '\tif (!state.profile_hash)\n\t\tdiff_res.need_reload = false;',
                         'if (!state.profile_hash)\n\t\tdie("XR30: wireless profile write failed");')
    changes = {wifi: uc, converter: converted, setup: saved,
               schema_file: radio_schema(schema_file.read_text())}
    for name in DAT_FILES:
        dat = (root / L1).with_name(name)
        changes[dat] = radio_template(dat.read_text())
    return changes


def overlay(root, profile, lan):
    """Validate every anchor before writing to an ephemeral source checkout."""
    from tuning_2512 import application_changes

    cfg = config(profile, lan)
    check_config(cfg, profile, lan)
    for name, sha in AUDITED.items():
        require(hashlib.sha256((root / name).read_bytes()).hexdigest() == sha, f'upstream drift: {name}')
    recipe = (root / 'target/linux/mediatek/image/filogic.mk').read_text().split('define Device/cmcc_xr30-emmc\n')
    require(len(recipe) == 2 and 'IMAGE/sysupgrade.bin := sysupgrade-tar | append-metadata' in
            recipe[1].split('endef')[0], 'wrong image recipe')
    dts = replace_once((root / DTS).read_text(), 'max-frequency = <52000000>;',
                       'max-frequency = <26000000>;')
    mk = root / 'package/Makefile'
    line = '$(call prepare_rootfs,$(TARGET_DIR),$(TOPDIR)/files)'
    prepared = replace_once(mk.read_text(), line, line[:-1] + ',' + OFF + ')')
    files = root / 'files'
    require(all(not p.exists() and not p.is_symlink() for p in (files, root / '.config')),
            'use a fresh checkout without files/ or .config')
    apps = application_changes(root, profile)
    changes = {**apps, **wireless_changes(root), **firewall_changes(root), root / DTS: dts, mk: prepared,
               root / '.config': cfg, files / 'etc/config/turboacc': TURBO}
    if profile == 'full':
        changes[files / 'etc/config/fstab'] = FSTAB
    for dest, text in changes.items():
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(text, encoding='utf-8', newline='\n')
    return {dest.relative_to(root).as_posix(): hashlib.sha256(dest.read_bytes()).hexdigest() for dest in apps}


def install_core(archive, root):
    require(hashlib.sha256(archive.read_bytes()).hexdigest() == CORE_SHA, 'mihomo SHA256 mismatch')
    with gzip.open(archive) as f:
        binary = f.read(72 * 1024 * 1024)
    require(len(binary) == 63111294 and binary[:6] == b'\x7fELF\x02\x01' and binary[18:20] == b'\xb7\x00',
            'unexpected core length or ELF architecture')
    require(hashlib.sha256(binary).hexdigest() == CORE_ELF_SHA, 'unexpected core ELF digest')
    dest = root / 'files' / CORE_PATH
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(binary)
    dest.chmod(0o755)
    return CORE_ELF_SHA


def run(*cmd, cwd=None):
    subprocess.run(cmd, check=True, cwd=cwd)


def revision(path):
    return subprocess.check_output(['git', '-C', path, 'rev-parse', 'HEAD'], text=True).strip()


def checkout(path, repo, sha):
    path.mkdir(parents=True, exist_ok=False)
    run('git', 'init', '-q', cwd=path)
    run('git', 'fetch', '--depth=1', '--no-tags', f'https://github.com/{repo}.git', sha, cwd=path)
    run('git', 'checkout', '-q', '--detach', 'FETCH_HEAD', cwd=path)
    require(revision(path) == sha, f'unexpected commit for {repo}')


def prepare(root, profile, lan, bundle):
    lan_address(lan)
    require(not bundle or profile != 'baseline', 'baseline must not include a proxy core')
    evidence = root.parent / 'evidence'
    evidence.mkdir(exist_ok=True)  # build_2512.sh has already recorded the workflow run
    checkout(root, *SOURCE)
    (evidence / 'upstream-source-sha.txt').write_text(revision(root) + '\n')
    (evidence / 'lan-ip.txt').write_text(lan + '\n')
    (evidence / 'profile.txt').write_text(profile + '\n')
    feeds = (root / 'feeds.conf.default').read_text().splitlines()
    require(feeds == [f'src-git {n} https://github.com/openwrt/{n}.git^{sha}' for n, sha in FEEDS.items()]
            and not (root / 'feeds.conf').exists(), 'unreviewed feeds configuration')
    run('./scripts/feeds', 'update', '-a', cwd=root)
    with (evidence / 'feeds-shas.txt').open('w') as log:
        for name, sha in FEEDS.items():
            require(revision(root / 'feeds' / name) == sha, f'{name}: feed SHA mismatch')
            print(name, sha, file=log)
    run('./scripts/feeds', 'install', '-a', cwd=root)
    for name, (repo, sha, packages) in EXTRAS.items():
        if Path(packages[0]).name not in PROFILES[profile]:
            continue
        source = root.parent / name
        checkout(source, repo, sha)
        (evidence / f'{name}-source-sha.txt').write_text(sha + '\n')
        for path in packages:
            pkg = source / path
            require((pkg / 'Makefile').is_file(), f'missing {path}')
            dest = root / 'package/xr30' / pkg.name
            shutil.copytree(pkg, dest, symlinks=True)
            if pkg.name == 'luci-app-openclash':
                recipe = dest / 'Makefile'
                require(not recipe.is_symlink(), 'unexpected OpenClash Makefile link')
                recipe.write_text(openclash_recipe(recipe.read_text(encoding='utf-8')), encoding='utf-8', newline='\n')
                (evidence / 'openclash-makefile-sha256.txt').write_text(hashlib.sha256(recipe.read_bytes()).hexdigest() + '\n')
    apps = overlay(root, profile, lan)
    if apps:
        (evidence / 'application-shas.json').write_text(json.dumps(apps, indent=2, sort_keys=True) + '\n')
    shutil.copyfile(root / '.config', evidence / 'requested-config.txt')
    if bundle:
        archive = root.parent / 'mihomo.gz'
        run('curl', '--fail', '--location', '--proto', '=https', '--retry', '2', '-o', archive, CORE)
        sha = install_core(archive, root)
        (evidence / 'core.txt').write_text(f'{CORE}\ngzip={CORE_SHA}\nelf={sha}\n')
    else:
        (evidence / 'core.txt').write_text('not bundled\n')


def preview(root, profile, lan):
    """Resolve the requested end stage without sharing any inputs with baseline."""
    require(profile in ('performance', 'full') and not root.exists(), 'preview needs a fresh build')
    ev = root.parent.resolve() / 'evidence'
    with TemporaryDirectory(dir=ev.parent, prefix='preview-') as tmp:
        src = Path(tmp).resolve() / 'openwrt'
        prepare(src, profile, lan, False)
        requested = (src / '.config').read_text()
        (ev / f'preview-{profile}-requested.txt').write_text(requested)
        run('make', 'defconfig', cwd=src)
        selected = (src / '.config').read_text()
        (ev / f'preview-{profile}-selected.txt').write_text(selected)
        if profile == 'full':
            # Capture generated dependencies and a one-variable negative control
            # for run 52418668754. Never modify the actual defconfig result.
            metadata = (src / 'tmp/.config-package.in').read_text(errors='replace')
            stanzas = re.findall(r'(?ms)^[ \t]*(?:menu)?config PACKAGE_(?:luci-app-store|tar|xz|xz-utils)\n'
                                 r'.*?(?=^[ \t]*(?:menu)?config |\Z)', metadata)
            (ev / 'preview-store-deps.txt').write_text('\n'.join(stanzas))
            control = ev / 'preview-without-xz-utils.txt'
            fragment = src.parent / 'control.config'
            fragment.write_text(replace_once(requested, 'CONFIG_PACKAGE_xz-utils=y\n', ''))
            run('./scripts/config/conf', f'--defconfig={fragment}', '-w', control, 'Config.in', cwd=src)
            require((src / '.config').read_text() == selected, 'control overwrote selected config')
            for label, value in [('without xz-utils', control.read_text()), ('requested', selected)]:
                packages = set(re.findall(r'^CONFIG_PACKAGE_(\S+)=y$', value, re.M))
                print(f'{label}:', sorted(packages & {'xz-utils', 'xz', 'tar', 'luci-app-store'}))
        check_driver_options(selected)
        check_config(selected, profile, lan, resolved=True)
        print(f'{profile}: end-stage Kconfig preview passed; no packages built')


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('mode', choices=['prepare', 'verify', 'preview'])
    ap.add_argument('root', type=Path)
    ap.add_argument('profile', choices=PROFILES)
    ap.add_argument('lan')
    ap.add_argument('--bundle-core', action='store_true')
    args = ap.parse_args()
    try:
        if args.mode == 'prepare':
            prepare(args.root, args.profile, args.lan, args.bundle_core)
        elif args.mode == 'preview':
            preview(args.root, args.profile, args.lan)
        else:
            selected = (args.root / '.config').read_text()
            active = check_driver_options(selected)
            check_config(selected, args.profile, args.lan, resolved=True)
            (args.root.parent / 'evidence/driver-options.json').write_text(
                json.dumps(active, indent=2, sort_keys=True) + '\n')
            print(f'{args.profile}: target, package selections, LAN, MT7981 options OK (Kconfig only)')
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        sys.exit(f'ERROR: {exc}')
