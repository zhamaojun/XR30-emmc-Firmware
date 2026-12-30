"""Offline tests for the independent XR30 port. No source fetch or device required."""
import contextlib
import hashlib
import io
import json
from pathlib import Path
import re
import struct
import sys
import tarfile
import unittest
from unittest.mock import patch
import zlib

from _tempdir_helper import test_tempdir as scratch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import firmware_preflight as preflight
import inspect_2512 as gate
import preflight_2512 as source_gate
import verify_images as sizes
import xr30_2512 as x
import xr30_image as image

LAN = '192.168.88.1'


def put(root, name, value):
    file = root / name
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(value, encoding='utf-8', newline='\n')
    return file


def resolved_config(profile):
    cfg = x.config(profile, LAN) + ('CONFIG_TARGET_PROFILE="DEVICE_cmcc_xr30-emmc"\n'
                                    'CONFIG_TARGET_ARCH_PACKAGES="aarch64_cortex-a53"\n')
    if profile == 'full':
        cfg += ''.join(f'CONFIG_PACKAGE_{p}=y\n' for p in sorted(x.STORE_DEPS | {'TAR_XZ', 'TAR_GZIP'}))
    return cfg


def manifest(profile):
    packages = x.PROFILES[profile] | (x.STORE_DEPS if profile == 'full' else set())
    versions = {p: ('6.12.122-r1' if p.startswith('kmod-') else '1-r1') for p in packages}
    versions['kernel'] = '6.12.122~' + 'a' * 32 + '-r1'
    pins = {'kmod-mt_wifi': '6.12.122.7.6.7.3-r1', 'kmod-conninfra': '6.12.122.20250408-r1',
            'kmod-warp': '6.12.122.20250408-r1', 'luci-app-openclash': '0.48.002-r1',
            'tailscale': '1.106.4-r1', 'adguardhome': '1.0.1-r2', 'luci-app-diskman': '1.0.0-r4',
            'smartdns': '48.5-r1', 'luci-app-store': '0.2.1-r1'}
    return ''.join(f'{name} - {pins.get(name, version)}\n' for name, version in sorted(versions.items()))


class PortChecks(unittest.TestCase):
    def test_resolved_mtk_checks_all_flags_and_lists_all_differences(self):
        for profile in x.PROFILES:
            cfg = x.config(profile, LAN).replace('# CONFIG_WARP_MEMORY_LEAK_DBG is not set', '')
            flags = x.check_driver_options(cfg)
            self.assertEqual(len(flags), 96)
            # Independently extracted from config-common at b3511f2; no final LF.
            lines = sorted(f'CONFIG_{k}={v}' for k, v in flags.items())
            self.assertEqual(hashlib.sha256('\n'.join(lines).encode()).hexdigest(),
                             '68298355cd0618cdccbed6cf8017f187928b3d087f09ebddd306a7d5dca67090')
            bad = cfg.replace('CONFIG_MTK_MT_WIFI=m', 'CONFIG_MTK_MT_WIFI=y').replace('CONFIG_MTK_UAPSD=y', '')
            with self.assertRaisesRegex(ValueError, r'MTK_MT_WIFI:.*MTK_UAPSD:.*WED_UNEXPECTED:'):
                x.check_driver_options(bad + 'CONFIG_WED_UNEXPECTED=y\n')
            with self.assertRaisesRegex(ValueError, 'duplicate MT7981'):
                x.check_driver_options(cfg + 'CONFIG_MTK_WLAN_SERVICE=y\n')

    def test_ate_needs_wlan_service_and_reference_aspm_policy(self):
        for profile in x.PROFILES:
            for resolved in (False, True):
                cfg = resolved_config(profile) if resolved else x.config(profile, LAN)
                for name in ('ATE_SUPPORT', 'WLAN_SERVICE', 'PCIE_ASPM_DYM_CTRL_SUPPORT'):
                    key = 'CONFIG_MTK_' + name
                    off, on = f'# {key} is not set', key + '=y'
                    old = cfg.replace(off, on) if off in cfg else cfg.replace(on, off)
                    with self.subTest(profile=profile, key=key, resolved=resolved):
                        with self.assertRaisesRegex(ValueError, key):
                            x.check_config(old, profile, LAN, resolved=resolved)
                        with self.assertRaisesRegex(ValueError, name):
                            x.check_driver_options(old)

    def test_preflight_requires_every_fw4_default_off(self):
        opts = ''.join(f"\toption {key} '0'\n" for key in ('fullcone', 'brcmfullcone', 'fullcone4', 'fullcone6'))
        source_gate.check_fw4(opts)
        for bad in (opts + opts, opts.replace('brcmfullcone', 'unknown'), opts.replace("'0'", "'1'", 1)):
            with self.assertRaisesRegex(ValueError, 'firewall4'):
                source_gate.check_fw4(bad)

    def test_preflight_rejects_bad_archive_before_extraction(self):
        with scratch() as d, patch.object(source_gate.subprocess, 'run') as run:
            put(d, 'dl/' + source_gate.WIFI, 'truncated test file')
            with self.assertRaisesRegex(ValueError, 'checksum mismatch'):
                source_gate.check_sources(d, d)
            run.assert_not_called()

    def test_patch_replay_stops_on_first_failed_patch(self):
        with scratch() as d, patch.object(source_gate.subprocess, 'run') as run, contextlib.redirect_stdout(io.StringIO()):
            put(d, 'patches/002-second.patch', 'second')
            put(d, 'patches/001-first.patch', 'first')
            with self.assertRaisesRegex(ValueError, 'unexpected patch series'):
                source_gate.replay(d / 'patches', d, 3)
            run.assert_not_called()
            run.return_value.returncode = 1
            with self.assertRaisesRegex(ValueError, '001-first.patch'):
                source_gate.replay(d / 'patches', d, 2)
            self.assertEqual(run.call_count, 1)

    def test_preflight_precedes_expensive_build(self):
        build = (ROOT / 'scripts/build_2512.sh').read_text(encoding='utf-8')
        self.assertLess(build.index('stage preview '), build.index('stage prepare '))
        self.assertIn('${args[1]} == baseline && ${XR30_THROUGH:-baseline} != baseline', build)
        self.assertEqual(re.findall(r'^stage (\w+) ', build, re.M),
                         ['prepare', 'defconfig', 'verify', 'prereq', 'download', 'preflight', 'compile', 'inspect'])
        self.assertIn('Hunk #[0-9]+ FAILED', build)
        self.assertIn('Patch failed!', build)
        self.assertNotIn('IGNORE_ERRORS', build)

    def test_keep_build_stage_separate_from_openwrt_profile(self):
        build = (ROOT / 'scripts/build_2512.sh').read_text(encoding='utf-8')
        self.assertLess(build.index('unset PROFILE'), build.index('python3 scripts/xr30_2512.py prepare'))
        self.assertNotIn('$PROFILE', build.split('unset PROFILE', 1)[1])
        cfg = x.config('baseline', LAN)
        identity = ('CONFIG_TARGET_PROFILE="DEVICE_cmcc_xr30-emmc"\n'
                    'CONFIG_TARGET_ARCH_PACKAGES="aarch64_cortex-a53"\n')
        x.check_config(cfg + identity, 'baseline', LAN, resolved=True)
        for wrong in ('', identity.replace('DEVICE_cmcc_xr30-emmc', 'baseline'),
                      identity.replace('aarch64_cortex-a53', 'aarch64_generic')):
            with self.assertRaises(ValueError):
                x.check_config(cfg + wrong, 'baseline', LAN, resolved=True)

    def test_openclash_translator_is_ready_before_parallel_build(self):
        anchor = 'include $(INCLUDE_DIR)/package.mk'
        mk = anchor + '\n\tpo2lmo $(po) out.lmo\n'
        patched = x.openclash_recipe(mk)
        self.assertLess(patched.index('PKG_BUILD_DEPENDS:=luci-base/host'), patched.index(anchor))
        for bad in (patched, mk + mk, anchor, mk.replace(anchor, '')):
            with self.assertRaises(ValueError):
                x.openclash_recipe(bad)

    def test_staged_build_and_source_pins(self):
        workflow = (ROOT / '.github/workflows/build-xr30-2512.yml').read_text(encoding='utf-8')
        self.assertRegex(workflow, r'performance:\s+needs: baseline')
        self.assertRegex(workflow, r'full:\s+needs: performance')
        self.assertEqual(workflow.count('steps: *build-steps'), 2)
        self.assertIn('default: baseline', workflow)
        self.assertIn('default: false', workflow)
        self.assertIn('persist-credentials: false', workflow)
        self.assertIn('XR30_THROUGH: ${{ inputs.profile }}', workflow)
        for action in re.findall(r'uses: (\S+)', workflow):
            self.assertRegex(action, r'^actions/[\w-]+@[a-f0-9]{40}$')
        self.assertEqual(x.SOURCE, ('shiyu1314/openwrt-source', '10a032bd64de5ace04cc28f8ad6300e4173352d0'))
        self.assertEqual(set(x.FEEDS), {'packages', 'luci', 'routing', 'telephony', 'video'})
        for sha in [*x.FEEDS.values(), *(repo[1] for repo in x.EXTRAS.values())]:
            self.assertRegex(sha, r'^[0-9a-f]{40}$')
        for sha in [*x.AUDITED.values(), *gate.HASHES.values(), *gate.FULL_HASHES.values(), x.CORE_SHA, x.CORE_ELF_SHA]:
            self.assertRegex(sha, r'^[0-9a-f]{64}$')
        self.assertIn('740103d655bcee6da7bc3b49b1cfdfdee4cd5bb6',
                      (ROOT / '.github/workflows/build-xr30-custom.yml').read_text(encoding='utf-8'))

    def test_feature_ref_dispatch_routes_only_the_exact_port_pin(self):
        caller = (ROOT / '.github/workflows/build-xr30-custom.yml').read_text(encoding='utf-8')
        callee = (ROOT / '.github/workflows/build-xr30-2512.yml').read_text(encoding='utf-8')
        port, legacy = caller.split('  xr30_2512:\n', 1)[1].split('\n  build:\n', 1)
        self.assertIn(f"if: inputs.source_ref == '{x.SOURCE[1]}'", port)
        self.assertIn(f"if: inputs.source_ref != '{x.SOURCE[1]}'", legacy)
        self.assertIn('uses: ./.github/workflows/build-xr30-2512.yml', port)
        self.assertIn('bundle_core: false', port)
        self.assertNotIn('secrets:', port)
        interface = callee.split('  workflow_call:\n', 1)[1].split('  workflow_dispatch:\n', 1)[0]
        for key in ('profile', 'lan_ip'):
            self.assertIn(key + ': ${{ inputs.' + key + ' }}', port)
            self.assertIn(key + ':\n        type: string\n        required: true', interface)
        self.assertIn('bundle_core:\n        type: boolean\n        default: false', interface)
        self.assertNotIn('source_ref', callee)

    def test_clean_profile_configs(self):
        self.assertTrue(x.BASE < x.PROFILES['performance'] < x.PROFILES['full'])
        for profile in x.PROFILES:
            cfg = x.config(profile, LAN)
            x.check_config(cfg, profile, LAN)
            self.assertIn('CONFIG_TARGET_PREINIT_BROADCAST="192.168.88.255"', cfg)
            self.assertIn('CONFIG_PACKAGE_kmod-mediatek_hnat=y', cfg)
            self.assertNotIn('CONFIG_PACKAGE_dockerd=y', cfg)
            self.assertNotIn('CONFIG_PACKAGE_irqbalance=y', cfg)
            self.assertNotIn('DEVICE_cmcc_rax3000m', cfg)
            self.assertEqual('CONFIG_PACKAGE_luci-app-openclash=y' in cfg, profile != 'baseline')
            self.assertEqual('CONFIG_PACKAGE_luci-app-tailscale-community=y' in cfg, profile == 'full')
            self.assertEqual('CONFIG_PACKAGE_luci-app-adguardhome=y' in cfg, profile == 'full')
        self.assertIn("option fastpath 'mediatek_hnat'", x.TURBO)
        self.assertIn("option fullcone '0'", x.TURBO)
        self.assertIn("option auto_mount '0'", x.FSTAB)

    def test_store_needs_xz_menu_and_resolved_dependency_chain(self):
        cfg = x.config('full', LAN)
        self.assertNotIn('CONFIG_PACKAGE_tar=y', cfg)
        with self.assertRaisesRegex(ValueError, 'xz-utils'):
            x.check_config(cfg.replace('CONFIG_PACKAGE_xz-utils=y', ''), 'full', LAN)
        resolved = resolved_config('full')
        x.check_config(resolved, 'full', LAN, resolved=True)
        for pkg in x.STORE_DEPS | {'xz-utils', 'luci-app-store', 'TAR_XZ', 'TAR_GZIP'}:
            with self.subTest(pkg=pkg), self.assertRaisesRegex(ValueError, pkg):
                x.check_config(resolved.replace(f'CONFIG_PACKAGE_{pkg}=y', ''), 'full', LAN, resolved=True)
            if not pkg.startswith('TAR_'):
                with self.assertRaisesRegex(ValueError, pkg):
                    x.check_manifest(manifest('full').replace(pkg + ' - ', 'missing - ', 1), 'full')
        with self.assertRaisesRegex(ValueError, 'store version drift'):
            x.check_manifest(manifest('full').replace('0.2.1-r1', '0.1.0-r1'), 'full')

    def test_yjit_off_without_removing_ruby_or_yaml(self):
        for profile in ('performance', 'full'):
            cfg = resolved_config(profile)
            for line in ('CONFIG_PACKAGE_ruby=y', 'CONFIG_PACKAGE_ruby-yaml=y', '# CONFIG_RUBY_ENABLE_YJIT is not set'):
                self.assertIn(line, cfg)
                with self.assertRaises(ValueError):
                    x.check_config(cfg.replace(line, ''), profile, LAN, resolved=True)
            with self.assertRaisesRegex(ValueError, 'YJIT'):
                x.check_config(cfg + 'CONFIG_RUBY_ENABLE_YJIT=y\n', profile, LAN, resolved=True)

    def test_preview_isolated_control_and_missing_store(self):
        with scratch() as d, contextlib.redirect_stdout(io.StringIO()):
            ev = d / 'evidence'
            ev.mkdir()
            marker = put(ev, 'profile.txt', 'baseline')
            def prepare(src, profile, lan, bundle):
                self.assertNotEqual(src, d / 'openwrt')
                put(src, '.config', x.config(profile, lan))
                put(src, 'tmp/.config-package.in', '\tconfig PACKAGE_luci-app-store\n\t\tdepends on PACKAGE_xz-utils\n')

            def run(*args, cwd):
                if args == ('make', 'defconfig'):
                    put(cwd, '.config', selected)
                else:
                    self.assertEqual(args[0], './scripts/config/conf')
                    self.assertEqual(args[2:], ('-w', ev.resolve() / 'preview-without-xz-utils.txt', 'Config.in'))
                    control = Path(args[1].removeprefix('--defconfig=')).read_text()
                    self.assertEqual(control, x.config('full', LAN).replace('CONFIG_PACKAGE_xz-utils=y\n', ''))
                    args[3].write_text(control.replace('CONFIG_PACKAGE_luci-app-store=y', ''))

            # On sandboxed Windows use the same workspace scratch helper as the
            # outer fixture. Linux CI still exercises TemporaryDirectory cleanup.
            with contextlib.ExitStack() as stack:
                stack.enter_context(patch.object(x, 'prepare', prepare))
                stack.enter_context(patch.object(x, 'run', run))
                if sys.platform == 'win32':
                    def tempdir(*, dir, prefix):
                        self.assertEqual(dir, d.resolve())
                        self.assertEqual(prefix, 'preview-')
                        return scratch()
                    stack.enter_context(patch.object(x, 'TemporaryDirectory', tempdir))
                selected = resolved_config('full')
                x.preview(d / 'openwrt', 'full', LAN)
                self.assertIn('depends on PACKAGE_xz-utils', (ev / 'preview-store-deps.txt').read_text())
                selected = selected.replace('CONFIG_PACKAGE_luci-app-store=y', '')
                with self.assertRaisesRegex(ValueError, 'luci-app-store'):
                    x.preview(d / 'openwrt', 'full', LAN)
            self.assertEqual(marker.read_text(), 'baseline')
            self.assertEqual(list(d.iterdir()), [ev])
            self.assertEqual((ev / 'preview-full-selected.txt').read_text(), selected)

    def test_store_requires_frontend_and_apk_files(self):
        with scratch() as d:
            files = [put(d, name, 'test') for name in (
                'usr/lib/lua/luci/controller/store.lua', 'www/luci-static/istore/index.js',
                'usr/libexec/taskd', 'usr/libexec/tar-gnu', 'usr/libexec/xz-lzmautils',
                'etc/apk/keys/istore.pem', 'etc/apk/repositories.d/compat.list')]
            version = put(d, 'etc/.app_store.version', '0.2.1-r1\n')
            gate.check_store(d)
            for path in files:
                path.write_text('')
                with self.assertRaisesRegex(ValueError, 'empty'):
                    gate.check_store(d)
                path.write_text('test')
            version.write_text('other')
            with self.assertRaisesRegex(ValueError, 'version mismatch'):
                gate.check_store(d)

    def test_lan_overrides_and_rejections(self):
        for invalid in ('192.168.88.0', '192.168.88.255', '192.168.88.256', '127.0.0.1',
                        '100.64.1.1', '8.8.8.8', '::1', '10.0.0.1/24', '10.0.0.1\nmore'):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                x.config('full', invalid)
        for lan in ('172.16.7.1', '10.0.34.1', LAN):
            with scratch() as d:
                opts = x.options(lan)
                board = put(d, 'etc/board.d/99-lan-ip', 'json_select lan\njson_add_string ipaddr "' + lan +
                            '"\njson_add_string netmask "255.255.255.0"\nboard_config_flush\n')
                put(d, 'lib/preinit/00_preinit.conf', ''.join(
                    f'pi_{k}={opts["TARGET_PREINIT_" + k.upper()]}\n' for k in ['ip', 'broadcast', 'netmask']))
                gate.check_lan(d, lan)
                board.write_text(board.read_text() + 'json_add_string ipaddr "192.168.1.1"\n')
                with self.assertRaises(ValueError):
                    gate.check_lan(d, lan)

    def test_reject_defconfig_drift(self):
        cfg = x.config('baseline', LAN)
        for bad in [cfg + 'CONFIG_TARGET_MULTI_PROFILE=y\n', cfg + 'CONFIG_PACKAGE_irqbalance=y\n',
                    cfg + 'CONFIG_TARGET_mediatek_filogic_DEVICE_cmcc_xr30-nand=y\n',
                    cfg.replace('CONFIG_MTK_FIRST_IF_EEPROM_FLASH=y', ''), cfg.replace(LAN, '192.168.2.1'),
                    cfg.replace('CONFIG_MTK_MT_WIFI=m', 'CONFIG_MTK_MT_WIFI=n'),
                    cfg.replace('mt7981-fw-20261117', 'mt7981-fw-20250408'),
                    cfg.replace('CONFIG_PACKAGE_wifi-dats=y', 'CONFIG_PACKAGE_wifi-dats=m')]:
            with self.assertRaises(ValueError):
                x.check_config(bad, 'baseline', LAN)

    def test_mt_wifi_wext_power_fields_required_after_defconfig(self):
        for profile in x.PROFILES:
            cfg = resolved_config(profile)
            x.check_config(cfg, profile, LAN, resolved=True)
            for key in ('MTK_WIFI_EAP_FEATURE', 'MTK_MGMT_TXPWR_CTRL'):
                bad = cfg.replace(f'CONFIG_{key}=y', f'# CONFIG_{key} is not set')
                with self.subTest(profile=profile, key=key), self.assertRaisesRegex(ValueError, key):
                    x.check_config(bad, profile, LAN, resolved=True)

    def test_whnat_requires_map_routing_table_and_its_selects(self):
        for profile in x.PROFILES:
            cfg = resolved_config(profile)
            x.check_config(cfg, profile, LAN, resolved=True)
            for key in ('MTK_MAP_SUPPORT', 'MTK_INTERWORKING', 'MTK_WNM_SUPPORT',
                        'MTK_DOT11K_RRM_SUPPORT', 'MTK_DOT11R_FT_SUPPORT', 'MTK_DOT11W_PMF_SUPPORT'):
                bad = cfg.replace(f'CONFIG_{key}=y', f'# CONFIG_{key} is not set')
                with self.subTest(profile=profile, key=key), self.assertRaisesRegex(ValueError, key):
                    x.check_config(bad, profile, LAN, resolved=True)

    def test_map_association_profile_and_reference_revision(self):
        r2, r3 = ('CONFIG_MTK_MAP_R2_VER_SUPPORT', 'CONFIG_MTK_MAP_R3_VER_SUPPORT')
        for profile in x.PROFILES:
            for resolved in (False, True):
                cfg = resolved_config(profile) if resolved else x.config(profile, LAN)
                x.check_config(cfg, profile, LAN, resolved=resolved)
                # Kconfig hides R3 completely when R2 is disabled (run 52380384532).
                old = cfg.replace(f'{r2}=y', f'# {r2} is not set').replace(f'{r3}=y\n', '')
                for key, bad in [(r2, old), (r3, cfg.replace(f'{r3}=y', f'# {r3} is not set'))]:
                    with self.subTest(profile=profile, resolved=resolved, key=key), self.assertRaisesRegex(ValueError, key):
                        x.check_config(bad, profile, LAN, resolved=resolved)

    def test_map_channel_query_requires_offchannel_type_in_all_profiles(self):
        key = 'CONFIG_MTK_OFFCHANNEL_SCAN_FEATURE'
        for profile in x.PROFILES:
            for resolved in (False, True):
                cfg = resolved_config(profile) if resolved else x.config(profile, LAN)
                x.check_config(cfg, profile, LAN, resolved=resolved)
                bad = cfg.replace(f'{key}=y', f'# {key} is not set')
                with self.subTest(profile=profile, resolved=resolved), self.assertRaisesRegex(ValueError, key):
                    x.check_config(bad, profile, LAN, resolved=resolved)

    def test_both_netif_rx_ni_paths_disabled_even_after_defconfig(self):
        for profile in x.PROFILES:
            for resolved in (False, True):
                cfg = resolved_config(profile) if resolved else x.config(profile, LAN)
                x.check_config(cfg, profile, LAN, resolved=resolved)
                for key in ('MTK_SNIFFER_SUPPORT', 'MTK_SNIFFER_RADIOTAP_SUPPORT'):
                    opt = f'# CONFIG_{key} is not set'
                    for bad in (cfg.replace(opt, ''), cfg.replace(opt, f'CONFIG_{key}=y'), cfg + f'CONFIG_{key}=y\n'):
                        with self.subTest(profile=profile, key=key, resolved=resolved), self.assertRaisesRegex(ValueError, key):
                            x.check_config(bad, profile, LAN, resolved=resolved)

    def test_firewall_patch_context_follows_fullcone_default(self):
        with scratch() as d:
            initial = '@@\n' + ''.join(f"+\toption {key} '1'\n" for key in ('fullcone', 'fullcone4', 'fullcone6'))
            context = "@@\n \toption fullcone '1'\n+\toption brcmfullcone '0'\n"
            first = put(d, x.FW_PATCH, initial)
            second = put(d, x.FW_BCM_PATCH, context)
            result = x.firewall_changes(d)
            self.assertEqual(result[first], initial.replace("'1'", "'0'"))
            self.assertEqual(result[second], context.replace("'1'", "'0'"))
            self.assertEqual(result[first].splitlines()[1][1:], result[second].splitlines()[1][1:])
            for bad in (context * 2, context.replace(' \t', '+\t'), context.replace("'0'", "'1'")):
                put(d, x.FW_BCM_PATCH, bad)
                with self.assertRaises(ValueError):
                    x.firewall_changes(d)
            self.assertEqual(first.read_text(), initial)

    def test_calibration_config_cannot_revert_to_driver_defaults(self):
        cfg = x.config('full', LAN)
        for key in ('MTK_PRE_CAL_TRX_SET1_SUPPORT', 'MTK_PRE_CAL_TRX_SET2_SUPPORT', 'MTK_RLM_CAL_CACHE_SUPPORT'):
            opt_out = f'# CONFIG_{key} is not set'
            for bad in [cfg.replace(opt_out, ''), cfg.replace(opt_out, f'CONFIG_{key}=y'), cfg + f'CONFIG_{key}=y\n']:
                with self.subTest(key=key), self.assertRaisesRegex(ValueError, key):
                    x.check_config(bad, 'full', LAN)
        for option in ('MTK_FIRST_IF_IPAILNA=y', 'MTK_RTMP_FLASH_SUPPORT=y', 'MTK_RT_FIRST_IF_RF_OFFSET=0xc0000'):
            with self.subTest(option=option), self.assertRaisesRegex(ValueError, option.split('=')[0]):
                x.check_config(cfg.replace('CONFIG_' + option, ''), 'full', LAN)

    def test_manifest_and_installed_db_are_independent_checks(self):
        for profile in x.PROFILES:
            versions = x.check_manifest(manifest(profile), profile)
            dep = 'kernel=' + versions['kernel']
            db = ''.join(f'C:abc\nP:{k}\nV:{v}\nA:aarch64_cortex-a53\n' +
                         (f'D:{dep} kmod-other\n' if k.startswith('kmod-') else '') + '\n'
                         for k, v in versions.items())
            gate.check_apk(db, versions)
            for bad in [db + 'P:extra\nV:1\n', db + db, db.replace('P:kernel', 'P:missing'),
                        db.replace(dep, 'kernel=6.12.122~other-r1', 1), db.replace(dep, 'kernel', 1),
                        db.replace(dep, '', 1), db.replace(dep, dep + ' kernel>=6.12.122', 1)]:
                with self.assertRaises(ValueError):
                    gate.check_apk(bad, versions)
        full = manifest('full')
        for bad in [full.replace('1.106.4', '1.32.3'), full.replace('smartmontools', 'missing'),
                    full.replace('7.6.7.3', '7.6.7.2'), full + 'kmod-stray - 6.12.1220-r1\n',
                    full + 'libustream-mbedtls20201210 - 1\n', full + 'automount - 1\n', full + full]:
            with self.assertRaises(ValueError):
                x.check_manifest(bad, 'full')
        with self.assertRaises(ValueError):
            x.check_manifest(full, 'baseline')

    def test_build_index_must_match_kernel_abi_and_archive(self):
        with scratch() as d:
            file = put(d, 'test.bin', 'image')
            digest = sizes.sha256(file)
            entry = dict(type='sysupgrade', name=file.name, size=5, sha256=digest)
            linux = dict(version='6.12.122', vermagic='a' * 32, release='1')
            device = dict(images=[entry], supported_devices=[image.NATIVE])
            index = dict(target='mediatek/filogic', arch_packages='aarch64_cortex-a53',
                         version_number='25.12.7', linux_kernel=linux, profiles={gate.DEVICE_ID: device})
            kernel = x.check_manifest(manifest('baseline'), 'baseline')['kernel']
            gate.check_index(index, file, digest, kernel)
            for target, change in [(linux, {'vermagic': 'b' * 32}), (linux, {'release': '2'}),
                                   (entry, {'size': 6}), (entry, {'sha256': '0' * 64}),
                                   (device, {'supported_devices': [image.LEGACY]})]:
                with patch.dict(target, change), self.assertRaises(ValueError):
                    gate.check_index(index, file, digest, kernel)

    def test_initial_wifi_guards(self):
        dat = 'Default\nRadioOn=1\nAuthMode=OPEN\nEncrypType=NONE\nWPAPSK1=12345678\nWscConfMode=0\n'
        updated = x.radio_template(dat)
        for key in ('RadioOn=0', 'AuthMode=WPA2PSK', 'EncrypType=AES', 'WPAPSK1=\n'):
            self.assertIn(key, updated)
        for bad in (updated, dat + dat, dat.replace('WscConfMode=0', 'WscConfMode=1')):
            with self.assertRaises(ValueError):
                x.radio_template(bad)
        with scratch() as d:
            with self.assertRaises(ValueError):
                x.install_core(put(d, 'bad.gz', 'not an archive'), d)
            self.assertFalse((d / 'files').exists())
            with self.assertRaises(ValueError):
                x.prepare(d / 'new', 'baseline', LAN, True)
            self.assertFalse((d / 'new').exists())

    def test_no_fallback_psk_in_mtk_schema(self):
        original = {'ENC_2_DAT': {'psk2': ['WPA2PSK', 'AES']}, 'REINSTALL_CFGS': ['BssidNum'],
                    'VIF_CFGS': {'AuthMode': 'OPEN', 'EncrypType': 'NONE'},
                    'VIF_CFGS_IDX': {'WPAPSK': '12345678', 'SSID': ''}}
        patched = x.radio_schema(json.dumps(original))
        self.assertNotIn('12345678', patched)
        schema = json.loads(patched)
        self.assertEqual(schema['VIF_CFGS_IDX']['WPAPSK'], '')
        self.assertEqual(schema['VIF_CFGS']['AuthMode'], 'WPA2PSK')
        self.assertEqual(schema['REINSTALL_CFGS'], ['BssidNum', 'RadioOn'])
        with self.assertRaises(ValueError):
            x.radio_schema(patched)

    def test_menus_require_view_acl_and_login(self):
        with scratch() as d:
            for pkg, (route, view) in gate.MENUS.items():
                put(d, f'usr/share/luci/menu.d/{pkg}.json', json.dumps({route: {
                    'action': {'type': 'view', 'path': view}, 'depends': {'acl': [pkg]}}}))
                acl = {'read': {'ubus': {'tailscale': ['get_settings', 'get_status', 'get_subroutes'],
                                         'service': ['list'], 'luci.diskman': ['status']}, 'uci': ['adguardhome']},
                       'write': {'ubus': {'tailscale': ['do_login', 'do_logout', 'set_settings']},
                                 'uci': ['adguardhome']}}
                permissions = put(d, f'usr/share/rpcd/acl.d/{pkg}.json', json.dumps({pkg: acl}))
                with self.assertRaises(ValueError):
                    gate.check_menu(d, pkg)
                put(d, f'www/luci-static/resources/view/{view}.js', '/* fixture */')
                gate.check_menu(d, pkg)
                for method in {'luci-app-tailscale-community': ['do_login', 'set_settings', 'get_status'],
                               'luci-app-adguardhome': ['list', 'adguardhome'],
                               'luci-app-diskman': ['luci.diskman']}[pkg]:
                    permissions.write_text(json.dumps({pkg: acl}).replace(f'"{method}"', '"removed"'))
                    with self.subTest(pkg=pkg, missing=method), self.assertRaises(ValueError):
                        gate.check_menu(d, pkg)
                permissions.write_text('{}')
                with self.assertRaises(ValueError):
                    gate.check_menu(d, pkg)

    def test_service_and_storage_guards(self):
        gate.check_off("\toption enabled '0'\n", 'enabled', 'SQM')
        for bad in ('', 'option enabled 1', 'option enabled 0\noption enabled 1'):
            with self.assertRaises(ValueError):
                gate.check_off(bad, 'enabled', 'SQM')
        with scratch() as d:
            put(d, 'etc/uci-defaults/10-fstab', 'exit 0\n')
            gate.check_init_scripts(d)
            for value in ['mmcblk0p6', 'mkfs.ext4 ', 'fw_setenv ', 'parted ', 'dd of=/dev/']:
                put(d, 'etc/hotplug.d/block/invalid', '# test marker: ' + value + '\n')
                with self.assertRaises(ValueError):
                    gate.check_init_scripts(d)


def cells(*ints):
    return struct.pack('>' + 'I' * len(ints), *ints)


def fdt(nodes):
    """Encode only synthetic trees; no actual firmware or external tools."""
    strings = bytearray()
    body = bytearray()

    def padded(value):
        return value + bytes(-len(value) % 4)

    def node(name, items):
        body.extend(cells(1) + padded(name.encode() + b'\0'))
        for k, v in items.items():
            if isinstance(v, dict):
                node(k, v)
            else:
                if isinstance(v, str):
                    v = v.encode() + b'\0'
                body.extend(cells(3, len(v), len(strings)) + padded(v))
                strings.extend(k.encode() + b'\0')
        body.extend(cells(2))

    node('', nodes)
    body.extend(cells(9))
    end = 56 + len(body)
    return cells(0xd00dfeed, end + len(strings), 56, end, 40, 17, 16, 0, len(strings), len(body)) + bytes(16) + body + strings


def board_tree(clock=26000000):
    factory = {'partname': 'factory', 'nvmem-layout': {
        'eeprom@0': {'reg': cells(0, 4096), 'phandle': cells(1)},
        'macaddr@24': {'reg': cells(36, 6), 'phandle': cells(2)},
        'macaddr@2a': {'reg': cells(42, 6), 'phandle': cells(3)}}}
    return {'compatible': image.NATIVE, 'chosen': {'bootargs': 'root=PARTLABEL=rootfs rootwait'},
            'aliases': {'led-running': '/white', 'led-boot': '/red'},
            'white': {'gpios': cells(9, 34, 1)}, 'red': {'gpios': cells(9, 35, 1)},
            'gpio-keys': {'button-reset': {'gpios': cells(9, 1, 1)}, 'button-mesh': {'gpios': cells(9, 0, 1)}},
            'mmc': {'non-removable': b'', 'bus-width': cells(8), 'max-frequency': cells(clock),
                    'card@0': {'block': {'partitions': {'block-partition-factory': factory}}}},
            'wifi': {'nvmem-cells': cells(1), 'nvmem-cell-names': 'eeprom', 'status': 'okay'},
            'mac@1': {'nvmem-cells': cells(2)}, 'mac@0': {'nvmem-cells': cells(3)}}


def fake_archive(clock=26000000, bad_hash=False, extra=False):
    def payload(kind, data):
        return {'type': kind, 'arch': 'arm64', 'os': 'linux', 'data': data,
                'hash-1': {'algo': 'sha256', 'value': bytes(32) if bad_hash else hashlib.sha256(data).digest()}}

    kernel = fdt({'images': {'linux': payload('kernel', b'fixture'), 'board': payload('flat_dt', fdt(board_tree(clock)))},
                  'configurations': {'default': 'normal', 'normal': {'kernel': 'linux', 'fdt': 'board'}}})
    root = b'hsqs' + bytes(36) + struct.pack('<Q', 96) + bytes(48)
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode='w') as tar:
        folder = 'sysupgrade-cmcc_xr30-emmc'
        entry = tarfile.TarInfo(folder)
        entry.type = tarfile.DIRTYPE
        tar.addfile(entry)
        parts = {'CONTROL': b'BOARD=cmcc_xr30-emmc\n', 'kernel': kernel, 'root': root}
        if extra:
            parts['unexpected'] = b'not allowed'
        for key, data in parts.items():
            entry = tarfile.TarInfo(folder + '/' + key)
            entry.size = len(data)
            tar.addfile(entry, io.BytesIO(data))
    meta = bytes(8) + json.dumps({'compat_version': '1.0', 'supported_devices': [image.NATIVE],
        'version': {'board': 'cmcc_xr30-emmc', 'version': '25.12.7', 'dist': 'OpenWrt',
                    'target': 'mediatek/filogic'}}).encode()
    return append_block(stream.getvalue(), 1, meta)


def append_block(buf, kind, data):
    content = buf + data
    return content + struct.pack('>4sIB3xI', b'FWx0', zlib.crc32(content) ^ 0xffffffff, kind, len(data) + 16)


class ArchiveChecks(unittest.TestCase):
    def test_exact_limits_and_headroom(self):
        self.assertEqual((sizes.KERNEL_LIMIT, sizes.ROOT_LIMIT), (33554432, 2097152000))
        self.assertEqual(sizes.limit_errors(32505856, 2088763392), [])
        for args in ((1, 2097152001), (32505857, 1), (1, 2088763393), (0, 1), (1, 0)):
            self.assertTrue(sizes.limit_errors(*args))

    def test_fit_and_nested_metadata(self):
        with scratch() as d:
            file = d / 'arbitrary-name.bin'
            file.write_bytes(append_block(fake_archive(), 0, b'opaque-signature'))
            dst = d / 'root'
            info = image.inspect_image(file, image.NATIVE, require_2512=True, root_out=dst)
            self.assertEqual(info['clock_hz'], 26000000)
            self.assertEqual(dst.stat().st_size, 96)
            with self.assertRaises(FileExistsError):
                image.inspect_image(file, image.NATIVE, root_out=dst)
            with self.assertRaises(ValueError):
                image.inspect_image(file, image.LEGACY)

    def test_reject_tampering_wrong_clock_and_extra_data(self):
        buf = fake_archive()
        with scratch() as d:
            file = d / 'fake.bin'
            for data, msg in [(fake_archive(52000000), 'clock'), (fake_archive(bad_hash=True), 'mismatch'),
                              (fake_archive(extra=True), 'tar member'), (buf[:-1], 'trailer'),
                              (b'X' + buf[1:], 'CRC mismatch')]:
                file.write_bytes(data)
                with self.assertRaisesRegex(ValueError, msg):
                    image.inspect_image(file, image.NATIVE, require_2512=True)

    def test_calibration_led_and_root_must_match(self):
        for key, prop, value in [('wifi', 'eeprom-data', b'override'), ('white', 'gpios', cells(9, 35, 1)),
                                 ('chosen', 'bootargs', 'root=PARTLABEL=production rootwait'),
                                 ('mac@0', 'nvmem-cells', cells(2))]:
            tree = board_tree()
            tree[key][prop] = value
            with self.assertRaises(ValueError):
                image.check_board(image.fdt(fdt(tree)), image.NATIVE, filogic=True)


# Synthetic only: a passing fixture does not assert anything about the running device.
AUDIT_V2 = '''XR30_AUDIT_VERSION|2
XR30_READONLY|YES
XR30_BOARD|cmcc,xr30-emmc
XR30_MODEL|Synthetic XR30
XR30_BOOTARGS|root=PARTLABEL=rootfs
XR30_PARTITIONS_BEGIN
XR30_PART|u-boot-env|mmcblk0p1|524288|8192
XR30_PART|factory|mmcblk0p2|2097152|9216
XR30_PART|fip|mmcblk0p3|2097152|13312
XR30_PART|kernel|mmcblk0p4|33554432|17408
XR30_PART|rootfs|mmcblk0p5|2097152000|82944
XR30_PART||mmcblk0p6|59187920896|4179968
XR30_PARTITIONS_END
XR30_MMC_DEVICES_BEGIN
XR30_MMC|mmcblk0|61329113088
XR30_MMC|mmcblk0boot0|4194304
XR30_MMC|mmcblk0boot1|4194304
XR30_MMC_DEVICES_END
XR30_BOOTENV|dual_boot.current_slot|0
XR30_MOUNT|/dev/mmcblk0p5|/rom|squashfs
XR30_MOUNT|/dev/loop0|/overlay|f2fs
XR30_MOUNT|overlayfs:/overlay|/|overlay
XR30_P6_MOUNT|NO
XR30_SYSUPGRADE|FOUND
XR30_AUDIT_COMPLETE|YES
'''


class DevicePreflightChecks(unittest.TestCase):
    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        self.root = stack.enter_context(scratch())
        self.archive = self.root / 'sample'
        self.archive.write_bytes(fake_archive())
        self.digest = sizes.sha256(self.archive)

    def check(self, text, *, digest=True):
        audit = put(self.root, 'audit', text)
        argv = ['preflight', '--image', str(self.archive), '--target', image.NATIVE, '--audit', str(audit)]
        if digest is not None:
            argv.extend(['--expected-sha256', self.digest if digest is True else digest])
        self.output = io.StringIO()
        with patch.object(sys, 'argv', argv), contextlib.redirect_stdout(self.output):
            return preflight.main()

    def variants(self, replacements, *, malformed=False):
        for old, new in replacements:
            with self.subTest(field=old, replacement=new):
                self.assertEqual(AUDIT_V2.count(old), 1)
                text = AUDIT_V2.replace(old, new)
                if malformed:
                    with self.assertRaises(ValueError):
                        self.check(text)
                else:
                    self.assertEqual(self.check(text), 2)
                    self.assertNotIn('CHECKS PASSED', self.output.getvalue())

    def test_preflight_preserves_board_boundary(self):
        self.assertEqual(self.check(AUDIT_V2), 0)
        self.assertIn('NOT FLASH APPROVAL', self.output.getvalue())
        self.variants([(image.NATIVE, image.LEGACY), ('PARTLABEL=rootfs', 'wrong'),
                       ('PARTLABEL=rootfs', 'PARTLABEL=rootfs root=OTHER'), ('2097152000', '2147483648'),
                       ('PART||', 'PART|production|'), ('PART||', 'PART|kernel|'),
                       ('mmcblk0p5|2097152000', 'mmcblk0p7|2097152000')])

    def test_preflight_audit_framing(self):
        self.variants([('XR30_AUDIT_VERSION|2\nXR30_READONLY|YES\n', ''), ('VERSION|2', 'VERSION|99'),
                       ('READONLY|YES', 'READONLY|NO'), ('XR30_PARTITIONS_END\n', ''),
                       (image.NATIVE, image.NATIVE + '|extra'), ('XR30_PARTITIONS_BEGIN\n', ''),
                       ('XR30_MMC_DEVICES_BEGIN\n', ''), ('XR30_MMC_DEVICES_END\n', ''),
                       ('XR30_BOARD|', 'XR30_BOARD|other\nXR30_BOARD|'),
                       ('XR30_SYSUPGRADE|FOUND\n', ''), ('COMPLETE|YES', 'COMPLETE|NO'),
                       ('COMPLETE|YES', 'COMPLETE|YES\ntrailing data')], malformed=True)

    def test_preflight_slot_evidence(self):
        slot = 'XR30_BOOTENV|dual_boot.current_slot|0\n'
        self.variants([(slot, slot.replace('|0', '|1') + slot), (slot, slot * 2)], malformed=True)
        self.variants([(slot, ''), (slot, slot + 'XR30_BOOTENV|boot_part|0\n'),
                       (slot, slot + 'XR30_BOOTENV|bootconf|UNKNOWN\n'),
                       *[('current_slot|0', 'current_slot|' + n) for n in ('1', '2', 'UNKNOWN', '')]])

    def test_preflight_partition_identity_and_geometry(self):
        self.variants([('mmcblk0p6|', 'mmcblk0p5|'), ('mmcblk0boot1', 'mmcblk0boot0'),
                       ('|4179968', ''), ('|8192', '|-1'), ('|33554432', '|0')], malformed=True)
        self.variants([('XR30_PART||mmcblk0p6|59187920896|4179968\n', ''), ('|4179968', '|4178943'),
                       ('|17408', '|17409'), ('|82944', '|82943'), ('|59187920896', '|59187920895'),
                       ('|factory|', '|other|'), ('61329113088', '61329112576'),
                       ('XR30_MMC|mmcblk0boot0|4194304\n', ''), ('boot1|4194304', 'boot1|8192')])

    def test_preflight_mounts_and_upgrade(self):
        rom = 'XR30_MOUNT|/dev/mmcblk0p5|/rom|squashfs\n'
        self.variants([(rom, rom * 2), ('XR30_P6_MOUNT|NO\n', '')], malformed=True)
        self.variants([(rom, ''), ('mmcblk0p5|/rom', 'mmcblk0p6|/rom'), ('/rom|squashfs', '/rom|ext4'),
                       ('P6_MOUNT|NO', 'P6_MOUNT|YES'), ('P6_MOUNT|NO', 'P6_MOUNT|UNKNOWN'),
                       ('/dev/loop0', '/dev/mmcblk0p6'), ('SYSUPGRADE|FOUND', 'SYSUPGRADE|MISSING')])

    def test_preflight_v1_is_diagnostic_only(self):
        old = re.sub(r'(?m)^(XR30_PART\|.*)\|[0-9]+$', r'\1', AUDIT_V2.replace('VERSION|2', 'VERSION|1'))
        old = old.replace('XR30_P6_MOUNT|NO\n', '').replace('rootfs\n', 'rootfs rootwait\nXR30_DISTRO|Test|1\n')
        self.assertEqual(self.check(old), 2)
        self.assertIn('v1 lacks start sectors', self.output.getvalue())

    def test_preflight_requires_independent_identity(self):
        self.assertEqual(self.check(AUDIT_V2, digest=self.digest.upper()), 0)
        for digest in (None, self.digest[:16], 'g' * 64, '0' * 64):
            self.assertEqual(self.check(AUDIT_V2, digest=digest), 2)
        self.archive.write_bytes(append_block(fake_archive(), 0, b'other-archive'))
        self.assertEqual(self.check(AUDIT_V2), 2)
        self.assertIn('does not match', self.output.getvalue())


if __name__ == '__main__':
    unittest.main()
