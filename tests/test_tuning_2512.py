"""Local, synthetic application tests. No feeds, archive, router, or network needed."""
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import unittest
from unittest.mock import patch

from _tempdir_helper import test_tempdir as scratch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import inspect_2512 as gate
import tuning_2512 as t


def put(root, name, text):
    p = root / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(text.encode())
    return p


class BootAndDnsTests(unittest.TestCase):
    def shell(self, mock):
        # Replace the two absolute file checks. No init script or real UCI is invoked.
        code = t.asset('openclash.sh').replace('/var/etc/openclash.include', 'include')
        code = code.replace('/tmp/openclash.change', 'change')
        with scratch() as tmp:
            proc = subprocess.run(['bash', '--noprofile', '--norc', '-s'], cwd=tmp,
                                  input=(code + '\n' + mock).encode(), capture_output=True, timeout=20)
        self.assertEqual(proc.returncode, 0, proc.stderr.decode(errors='replace'))
        return proc.stdout.decode().splitlines()

    def test_shortcut_requires_disabled_clean_boot(self):
        out = self.shell(r'''
CRON_FILE=cron DNSMASQ_CONF_DIR=.
enable=0 redirect_dns=0 filter_aaaa_dns=0 cachesize_dns=0
uci_get_config() { printf '%s' "${!1}"; }
uci() { [ "$2:$3" = 'get:openclash.@overwrite[0]' ] || exit 99; [ "$overwrite" = 1 ]; }
pidof() { [ "$1" = "$running" ]; }
procd_running() { [ "$1" = "$running" ]; }
expect_cleanup() { if xr30_clean_boot; then echo "missed $*"; fi; }
xr30_clean_boot || exit 10
for key in enable redirect_dns cachesize_dns filter_aaaa_dns; do
    for state in '' 1 2 invalid; do
        printf -v "$key" '%s' "$state"
        expect_cleanup "$key:$state"
    done
    printf -v "$key" 0
done
overwrite=1 expect_cleanup overwrite
for running in clash openclash openclash-watchdog; do expect_cleanup "$running"; done
running=''
for f in include change dnsmasq_openclash_chnroute_pass.conf; do
    : > "$f"
    expect_cleanup "$f"
    rm "$f" || exit 11
done
for tag in cron-task overwrite-download; do
    echo "0 0 * * * job #openclash-$tag" > cron
    expect_cleanup "$tag"
done
echo '0 0 * * * unrelated' > cron
xr30_clean_boot || exit 12
grep() { return 2; }
expect_cleanup unreadable
CRON_FILE=absent
unset -f procd_running
expect_cleanup missing-procd
''')
        self.assertEqual(out, [])

    def test_save_only_first_instance_scalar_list_and_empty(self):
        out = self.shell(r'''
save_dnsmasq_server() { printf '%s\n' "$1"; }
config_get() {
    [ "$2" = cfgA ] || exit 11
    case "$mode:$3" in
        list:server_LENGTH) printf -v "$1" 2 ;;
        scalar:server) printf -v "$1" '%s' '/internal/192.168.88.2#5353' ;;
        *) printf -v "$1" '' ;;
    esac
}
config_list_foreach() {
    [ "$1:$2" = cfgA:server ] || exit 12
    "$3" 'fd12::1#6053'
    "$3" '/example.test/10.0.0.1'
}
for mode in list scalar empty; do
    xr30_first_masq=''
    xr30_save_servers cfgA
    xr30_save_servers cfgB
    [ "$xr30_first_masq" = cfgA ] || exit 13
done
''')
        self.assertEqual(out, ['fd12::1#6053', '/example.test/10.0.0.1', '/internal/192.168.88.2#5353'])

    def test_restore_does_not_need_wan_or_create_resolver_file(self):
        out = self.shell(r'''
uci() {
    [ "$#" = 3 ] && [ "$1" = -q ] || exit 11
    if [ "$2" = get ]; then
        local opt="${3#openclash.config.dnsmasq_}"
        [ -n "${!opt}" ] || return 1
        echo "${!opt}"
    else
        echo "$2 $3"
    fi
}
noresolv=0 resolvfile='missing WAN file' localuse=0 xr30_restore_resolver noresolv resolvfile localuse
noresolv=1 resolvfile='' localuse='' xr30_restore_resolver noresolv resolvfile localuse
noresolv='' resolvfile='' localuse='' xr30_restore_resolver noresolv resolvfile localuse
cachesize=0 filter_aaaa='' xr30_restore_resolver cachesize filter_aaaa
[ ! -e 'missing WAN file' ]
''')
        expected = []
        for values in [('0', 'missing WAN file', '0'), ('1', '', ''), ('', '', '')]:
            for key, val in zip(('noresolv', 'resolvfile', 'localuse'), values):
                expected += [f'set dhcp.@dnsmasq[0].{key}={val}' if val else f'delete dhcp.@dnsmasq[0].{key}',
                             f'delete openclash.config.dnsmasq_{key}']
        self.assertEqual(out, expected + ['set dhcp.@dnsmasq[0].cachesize=0', 'delete openclash.config.dnsmasq_cachesize',
                                          'delete dhcp.@dnsmasq[0].filter_aaaa', 'delete openclash.config.dnsmasq_filter_aaaa'])

    def test_domain_guard_before_ruby_for_regular_and_quick_start(self):
        out = self.shell(r'''
uci_get_config() { printf '%s' "${!1}"; }
LOG_ERROR() { echo blocked; }
ruby() { [ "${@: -2:1}" = "$file" ] && [ "${@: -1}" = "$redirect" ]; }
enable_custom_domain_dns_server=1 redirect=1
for file in 'candidate config' 'existing config'; do
    for custom_domain_dns_server in '' ' ' '10.0.0.1 another'; do
        if xr30_check_dns "$file" "$redirect"; then exit 11; fi
    done
    custom_domain_dns_server=127.0.0.1#5353 xr30_check_dns "$file" "$redirect" || exit 12
    enable_custom_domain_dns_server=0 xr30_check_dns "$file" "$redirect" || exit 13
done
redirect=0 xr30_check_dns "$file" 0 || exit 14
''')
        self.assertEqual(out, ['blocked'] * 6)
        self.assertIn('YAML.safe_load', t.dns_validator())

    @unittest.skipUnless(shutil.which('ruby'), 'requires host Ruby + YAML')
    def test_effective_yaml_rejects_implicit_resolvers(self):
        # Only the inline validator, with synthetic YAML and the standard library.
        ruby = t.dns_validator()
        valid = {'nameserver': ['10.0.0.1'], 'default-nameserver': ['fd12::1']}
        policy = {'proxy-server-nameserver-policy': {'example.test': ['10.0.0.1']}}
        proxy = {'proxy-server-nameserver': ['10.0.0.2']}
        cases = [(valid, '1', True), ({'enable': False}, '0', True), ({'enable': False}, '1', False),
                 (valid | {'respect-rules': True}, '1', False), (valid | policy, '1', False),
                 (valid | proxy | policy, '1', True), (valid | proxy | {'respect-rules': True}, '1', True),
                 (None, '1', False), ({}, '1', False)]
        for key in valid:
            cases += [(valid | {key: bad}, '1', False) for bad in ([], ['  '], '10.0.0.2', [1], None)]
        with scratch() as tmp:
            for dns, redirect, accepted in cases:
                file = put(tmp, 'test input.yaml', json.dumps({'dns': dns}))
                proc = subprocess.run(['ruby', '-ryaml', '-e', ruby, file, redirect],
                                      capture_output=True, timeout=8)
                self.assertEqual(proc.returncode, int(not accepted), (dns, proc.stderr))


class OverlayTests(unittest.TestCase):
    def test_profile_isolation_and_digests(self):
        with scratch() as root:
            self.assertEqual(t.application_changes(root, 'baseline'), {})
            self.assertEqual(gate.check_applications(root, 'baseline'), {})
            for fn in (t.application_changes, gate.check_applications):
                with self.assertRaisesRegex(ValueError, 'unknown'):
                    fn(root, 'other')
            put(root, t.HELPER, 'leak')
            with self.assertRaisesRegex(ValueError, 'unexpected application'):
                gate.check_applications(root, 'baseline')
        self.assertEqual(set(t.PATCHED), set(t.ORIGINAL))
        self.assertEqual([len(list(t.views(k))) for k in ('baseline', 'performance', 'full')], [0, 3, 4])
        for digest in [*t.ORIGINAL.values(), *gate.APPLICATION_HASHES.values(), t.VNSTAT_SHA,
                       *(h for _, _, h in t.views('full'))]:
            self.assertRegex(digest, r'^[a-f0-9]{64}$')

    def test_reject_drift_and_ambiguous_anchors(self):
        with scratch() as root:
            file = put(root, 'test', 'before\n')
            digest = sha256(file.read_bytes()).hexdigest()
            self.assertEqual(t.read_pinned(root, 'test', digest), 'before\n')
            file.write_bytes(b'before\r\n')
            with self.assertRaisesRegex(ValueError, 'drift'):
                t.read_pinned(root, 'test', digest)
            with self.assertRaisesRegex(ValueError, 'missing'):
                t.read_pinned(root, 'absent', digest)
        for invalid in ('a', 'ba', 'aab', 'abb'):
            with self.assertRaisesRegex(ValueError, 'ambiguous'):
                t.splice(invalid, 'a', 'b')

    def test_first_boot_preserves_global_management(self):
        src = ('ucitrack\nuci -q delete firewall.openclash\ncommit firewall\nmkdir -p /etc/openclash/config\n'
               '#long-running requests (streaming log)\nrestart uhttpd\nreload nginx\nrm -rf /tmp/luci-indexcache x')
        result = t.patch_defaults(src)
        self.assertEqual(result, 'ucitrack\nmkdir -p /etc/openclash/config\nrm -rf /tmp/luci-indexcache x')
        with self.assertRaises(ValueError):
            t.patch_defaults(result)

    def test_dns_presets_are_opt_in_and_scoped(self):
        group = "config dns_servers\n\toption enabled '1'\n"
        other = "config other\n\toption enabled '1'\n"
        self.assertEqual(t.patch_config(group * 37 + other), group.replace("'1'", "'0'") * 37 + other)
        for bad in (group * 36, group * 38, group.replace("'1'", "'2'") * 37):
            with self.assertRaises(ValueError):
                t.patch_config(bad)

    def test_yaml_and_runtime_switch_do_not_add_public_resolvers(self):
        src = '''      config_foreach yml_dns_get "dns_servers" "$2"
      if Value.dig('dns', 'nameserver').to_a.empty?
         public-doH
      # proxy-server-nameserver
      if ! default_proxy_servers.any? || all_proxied
         public-ip
      proxy_server_nameserver_policy = true
         if respect_rules || Value.dig('dns', 'respect-rules').to_s == 'true' || all_ns_proxied || proxy_server_nameserver_policy
         if all_psn_proxied
'''
        out = t.patch_yaml(src)
        self.assertNotIn('public-', out)
        self.assertIn('[ "$1" = 1 ] && config_foreach', out)
        self.assertIn('default_proxy_servers.reject!', out)
        self.assertIn('all_psn_proxied && default_proxy_servers.empty?', out)
        src = ("\t\tlocal ruby_result = SYS.call(ruby_cmd)\n"
               "config['dns']['proxy-server-nameserver'] = ['114.114.114.114', '119.29.29.29', '8.8.8.8', '1.1.1.1']\n"
               "YAML.dump(config, config_path)")
        out = t.patch_controller(src)
        self.assertNotIn('114.114.', out)
        self.assertLess(out.index('exit 2'), out.index('YAML.dump'))
        self.assertIn('HTTP.status(400', out)

    def test_repair_and_domain_controls_never_invent_an_upstream(self):
        src = '''o = s:taboption("dns", Button, "dnsmasq_fix", "old")
fs.writefile(resolv_file, "old")
uci:commit("dhcp")
o = s:taboption("dns", Flag, "enable_custom_domain_dns_server", "enable")
o.default = "114.114.114.114"
o.placeholder = translate("114.114.114.114 or 127.0.0.1#5300")
local cn_port_write = o.write
openclash_nginx.sh
o = s:taboption("dashboard", Value, "dashboard_password")'''
        result = t.patch_settings(src)
        for forbidden in ('114.114.', 'fs.writefile', 'uci:commit', 'uci:set', 'nginx.sh'):
            self.assertNotIn(forbidden, result)
        self.assertIn('dnsmasq enabled && /etc/init.d/dnsmasq restart', result)
        self.assertLess(result.index('redirect_dns'), result.index('dnsmasq restart'))
        domain = '''uci -q show "dhcp.@dnsmasq[0]" | awk
DNSMASQ_CONF_DIR=${DNSMASQ_CONF_DIR%*/}
   [ -z "$custom_domain_dns_server" ] && {
      custom_domain_dns_server="114.114.114.114"
   }
   if [ -s "/etc/openclash/custom/openclash_custom_domain_dns.list" ]; then'''
        result = t.patch_domain(domain)
        self.assertNotIn('114.114.', result)
        self.assertIn('-X show', result)
        self.assertIn('del_lock; exit 1', result)
        self.assertEqual(t.patch_watchdog('uci -q del dhcp.@dnsmasq[-1].server'),
                         'uci -q del dhcp.@dnsmasq[0].server')

    def test_luci_controls_without_real_rpc(self):
        subprocess.run(['node', ROOT / 'tests/xr30_2512_ui.js'], check=True, timeout=20)

    def test_image_gate_detects_drift_missing_hook_and_wrong_profile(self):
        with scratch() as root, patch.object(gate, 'check_application_links') as links:
            hashes = {n: gate.sha256(put(root, n, 'fixture:' + n)) for n in gate.APPLICATION_HASHES}
            with patch.object(gate, 'APPLICATION_HASHES', hashes):
                put(root, 'etc/config/vnstat', t.VNSTAT)
                put(root, t.HELPER, t.asset('xr30.js'))
                for pkg, view, _ in t.views('full'):
                    hook = t.view_call(pkg, 'full').replace(', ', ',')
                    put(root, 'www/' + view, "'require xr30';return view.extend({async render(){" + hook + '}});')
                result = gate.check_applications(root, 'full')
                links.assert_called_once_with(root)
                self.assertEqual(len(result), len(hashes) + 6)
                with self.assertRaisesRegex(ValueError, 'unexpected application'):
                    gate.check_applications(root, 'performance')
                smart = 'www/luci-static/resources/view/smartdns/smartdns.js'
                for name, bad in [(t.CONFIG, 'old'), ('etc/config/vnstat', 'all'), (t.HELPER, 'old'),
                                  (smart, 'missing'), (smart, (root / smart).read_text().replace('true', 'false'))]:
                    old = (root / name).read_bytes()
                    put(root, name, bad)
                    with self.assertRaisesRegex(ValueError, 'drift|hook'):
                        gate.check_applications(root, 'full')
                    (root / name).write_bytes(old)

    def test_startup_links_and_executables(self):
        with scratch() as root:
            scripts = [put(root, n, 'inert') for n in (t.INIT, t.YAML, 'etc/init.d/vnstat', 'etc/init.d/dnsmasq',
                                                       t.DOMAIN, t.WATCHDOG)]
            if os.name == 'nt':
                # Windows has no POSIX executable bits; the real check must still reject these files.
                with self.assertRaisesRegex(ValueError, 'not executable'):
                    gate.check_application_links(root)
                return
            for file in scripts:
                file.chmod(0o755)
            rc = root / 'etc/rc.d'
            rc.mkdir()
            for link in ('S99openclash', 'K15openclash', 'S60vnstat', 'S19dnsmasq'):
                (rc / link).symlink_to('../init.d/' + link[3:])
            gate.check_application_links(root)
            scripts[0].chmod(0o644)
            with self.assertRaisesRegex(ValueError, 'not executable'):
                gate.check_application_links(root)
            scripts[0].chmod(0o755)
            (rc / 'K15openclash').unlink()
            (rc / 'K15openclash').symlink_to('../init.d/dnsmasq')
            with self.assertRaisesRegex(ValueError, 'bad rc.d link'):
                gate.check_application_links(root)
            with self.assertRaisesRegex(ValueError, 'linked'):
                t.read_pinned(root, 'etc/rc.d/S60vnstat', gate.sha256(scripts[2]))
