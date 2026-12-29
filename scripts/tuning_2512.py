"""Audited, build-time changes for the 25.12.7 application profiles only."""
from hashlib import sha256
import re
import subprocess
import sys

from xr30_2512 import REPO, replace_once, require

ASSETS = REPO / 'configs/xr30-2512'
OC = 'package/xr30/luci-app-openclash/'
INIT = 'etc/init.d/openclash'
DEFAULTS = 'etc/uci-defaults/luci-openclash'
YAML = 'usr/share/openclash/yml_change.sh'
DOMAIN = 'usr/share/openclash/openclash_custom_domain_dns.sh'
WATCHDOG = 'usr/share/openclash/openclash_watchdog.sh'
CONTROLLER = 'usr/lib/lua/luci/controller/openclash.lua'
SETTINGS = 'usr/lib/lua/luci/model/cbi/openclash/settings.lua'
CONFIG = 'etc/config/openclash'
ORIGINAL = {
    INIT: 'f664f3a47a27bc38ff92e26d88fd90c6414d68162d0f4538eadde6f72a01fc44',
    DEFAULTS: '99f7913f04c9c3a0783650bbb9c4857a681de756ba92c5526fc74210dcb8ebe0',
    YAML: '963fed9a0b571513c8eb8da1fb38f394d1b19438957e5daede851709cd38c18d',
    CONTROLLER: '5eeeacd451a5604064a4dd4c7cf4d006b2f83fcc15b65e10d8db1bb3bc47a341',
    CONFIG: 'e615c5e056c803ce0721b158441d51425832bd9ca78da1037f07ca77cf7fd8cc',
    DOMAIN: '4bbc7cd3fcdde20f598495264f6db9c6007b5acb7b760e9d99c03ae8d64323cf',
    WATCHDOG: '43eb4949cb6ebeaa4a02bdc43a1320f9a6ec19f7a441133e84506d37f6634582',
    SETTINGS: 'eb6dd6823e1d85023168e699fe2c2a702bec62c03243148549baa7ec3ec3cf81',
}
# These package files are copied verbatim. Check at preview time AND after
# packaging; in particular, S99 alone says nothing about boot()'s side effects.
PATCHED = {
    INIT: '78129c88dc95db6884aa24b4d67f1c056d840f3c94cf98c016db156e86206fde',
    DEFAULTS: '02858c8036a8f23263baae0b6dab125e704c7a04771809483923e21fe092f5c3',
    YAML: '7cdaaec90b51030816332b178d4356b8d3546602f3a5422d499af335dd697d5c',
    CONTROLLER: '6b667def70760c591155a590b4bfa0b5d2120e11d649332207b3f407763cfa7c',
    CONFIG: '769256df8b9f56f1ca93ff15764a2adc5ac452a79f613c975c0457e86f27e17e',
    DOMAIN: '6c1a73dffb473dfc4ef477b068f934b48a9430c5dc0fb139f5fab6abe73c8904',
    WATCHDOG: '5c39c12078cdafebb08a3d0e3ca16f302fc0de1cba2a69f1328f88451db1e6be',
    SETTINGS: '084536bba1a42a031a512e0b201751b7992a33f5a8be24efb7429d3cdb72934c',
}
UCI_SHA = '5808e5b56f742362b939b2ad4986c1b92ff529afaf5c0c3495d4ce32e8966852'
VNSTAT_INIT_SHA = '682816648cde5be5f4ad9711094c473cc6c5f5f8d4c6338a54922dd1d0cab237'
VNSTAT_SRC = 'feeds/packages/net/vnstat2/files/vnstat.config'
VNSTAT_SHA = 'e7f6be11584d4c4c23ec97f950259445b62e55f8a4e5e627dca0c6fd037762f0'
VNSTAT = "config vnstat\n\tlist interface 'eth1'\n"
RESOURCES = 'www/luci-static/resources/'
HELPER = RESOURCES + 'xr30.js'
VIEWS = {
    'smartdns': ('smartdns/smartdns', 'd5ef869967e6466cfd40c2377ba5b8f08e5f5e46fae9339241013dfb7864224b'),
    'sqm': ('network/sqm', '4b2714a1454b21bc0fbaf9c21dd0035f235d4792af1a8db577bce8a708efc2c1'),
    'vnstat2': ('vnstat2/config', '71863b14c430718c8f0eec8a84ab20cff9842ff537ca84abf4d68642a8ae3e94'),
    'adguardhome': ('adguardhome/config', '0e0d9c17dda9f411a47065a9da5e10caf995d8d6c79519a844f8551380806ec7'),
}


def read_pinned(root, name, digest):
    path = root / name
    require(path.is_file() and path.resolve() == root.resolve() / name, f'missing or linked: {name}')
    data = path.read_bytes()
    require(sha256(data).hexdigest() == digest, f'application source drift: {name}')
    return data.decode('utf-8')


def asset(name):
    path = ASSETS / name
    require(path.is_file() and not path.is_symlink(), f'missing or linked asset: {name}')
    return path.read_text(encoding='utf-8')


def splice(text, start, stop, replacement=''):
    """Replace [start, stop); the second marker is retained."""
    require(text.count(start) == text.count(stop) == 1 and text.index(start) < text.index(stop),
            f'ambiguous application patch: {start!r} .. {stop!r}')
    return text[:text.index(start)] + replacement + text[text.index(stop):]


def patch_dnsmasq_dir(text):
    # The generated file is named after the real section ID, not @dnsmasq[0].
    # Match the pinned dnsmasq init's per-instance directory and strip filters.
    text = replace_once(text, 'uci -q show "dhcp.@dnsmasq[0]" | awk', 'uci -q -X show "dhcp.@dnsmasq[0]" | awk')
    return replace_once(text, 'DNSMASQ_CONF_DIR=${DNSMASQ_CONF_DIR%*/}', '''DNSMASQ_CONF_DIR=${DNSMASQ_CONF_DIR%%,*}
DNSMASQ_CONF_DIR=${DNSMASQ_CONF_DIR%/}
case "$DNSMASQ_CONF_DIR" in
   ''|/|*[!a-zA-Z0-9_/.-]*) DNSMASQ_CONF_DIR=/tmp/dnsmasq.d ;;
   /*) ;;
   *) DNSMASQ_CONF_DIR=/tmp/dnsmasq.d ;;
esac''')


def patch_init(text):
    text = patch_dnsmasq_dir(text)
    text = replace_once(text, '\nboot()\n{\n', '\n' + asset('openclash.sh') +
                        '\nboot()\n{\n   xr30_clean_boot && return 0\n')
    # Save and restore the same dnsmasq instance even if the user has several.
    text = splice(text, '         config_load "dhcp"\n         config_list_foreach ',
                  '         uci -q set openclash.config.dnsmasq_noresolv=',
                  '         local xr30_first_masq=""\n         config_load "dhcp"\n'
                  '         config_foreach xr30_save_servers dnsmasq\n'
                  '         uci -q set openclash.config.dnsmasq_localuse="$(uci -q get dhcp.@dnsmasq[0].localuse)"\n')
    old = 'uci -q del dhcp.@dnsmasq[-1].server'
    require(text.count(old) == 2, 'unexpected dnsmasq server deletions')
    text = text.replace(old, 'uci -q del dhcp.@dnsmasq[0].server')
    # State is recorded in the main config, never in a subscription override.
    for key in ('redirect_dns', 'cachesize_dns', 'filter_aaaa_dns', 'dnsmasq_server'):
        text = text.replace(f'$(uci_get_config "{key}")', f'$(uci -q get openclash.config.{key})')
    for key in ('dnsmasq_noresolv', 'dnsmasq_resolvfile', 'default_resolvfile',
                'dnsmasq_cachesize', 'dnsmasq_filter_aaaa'):
        text = replace_once(text, f'   {key}=$(uci_get_config "{key}")\n', '')
    text = splice(text, '      if [ "$dnsmasq_noresolv" == "0" ]', '   [ "$cachesize_dns" -eq 1 ] && {',
                  '      xr30_restore_resolver noresolv resolvfile localuse\n   }\n\n')
    for opt in ('cachesize', 'filter_aaaa'):
        text = replace_once(text, f'      uci -q set dhcp.@dnsmasq[0].{opt}="$dnsmasq_{opt}"\n',
                            f'      xr30_restore_resolver {opt}\n')
        text = replace_once(text, f'      uci -q delete openclash.config.dnsmasq_{opt}\n', '')
    # No external probe, WAN queries or writes to any resolv.conf on stop.
    text = splice(text, '   masq_port=$(uci -q get dhcp.@dnsmasq[0].port)\n',
                  '   /etc/init.d/dnsmasq restart\n\n}')
    # Install only a validated candidate. TUN retries call start_run_core()
    # again after the temporary file has moved; do not move it a second time.
    text = replace_once(text, '''   if ! $QUICK_START; then
      mv "$TMP_CONFIG_FILE" "$CONFIG_FILE"
      rm -rf "$TMP_CONFIG_FILE"
   fi
''', '')
    step = '      LOG_OUT "Step 4: Start Running The Clash Core..."'
    return replace_once(text, step, '''      local xr30_yaml="$TMP_CONFIG_FILE"
      $QUICK_START && xr30_yaml="$CONFIG_FILE"
      if ! xr30_check_dns "$xr30_yaml" "$enable_redirect_dns"; then
         LOG_ERROR "XR30: 请检查最终 DNS 配置：明确填写 nameserver、default-nameserver，按需填写 proxy-server-nameserver。未使用公网默认值。"
         start_fail
      fi
      if ! $QUICK_START; then
         mv "$TMP_CONFIG_FILE" "$CONFIG_FILE" || start_fail
      fi
''' + step)


def patch_defaults(text):
    # set_firewall() already registers the include when actually enabling the service.
    text = splice(text, 'uci -q delete firewall.openclash\n', 'mkdir -p /etc/openclash/config\n')
    return splice(text, '#long-running requests (streaming log)\n', 'rm -rf /tmp/luci-indexcache ')


def patch_yaml(text):
    # Preserve loop checks and reuse of configured addresses. Do not supply a
    # new resolver (including DoH) if the user has not provided one.
    text = replace_once(text, '      config_foreach yml_dns_get "dns_servers" "$2"',
                        '      [ "$1" = 1 ] && config_foreach yml_dns_get "dns_servers" "$2"')
    text = splice(text, "      if Value.dig('dns', 'nameserver').to_a.empty?\n",
                  '      # proxy-server-nameserver\n')
    text = splice(text, '      if ! default_proxy_servers.any? ||', '      proxy_server_nameserver_policy = ',
                  '      default_proxy_servers.reject! { |x| x.match?(proxied_server_reg) }\n')
    # Never announce a successful auto-fill with an empty list.
    condition = ("respect_rules || Value.dig('dns', 'respect-rules').to_s == 'true' || "
                 'all_ns_proxied || proxy_server_nameserver_policy')
    text = replace_once(text, '         if ' + condition,
                        '''         if default_proxy_servers.empty? && all_ns_proxied
            YAML.LOG_WARN('XR30: 请为节点指定可直连的 proxy-server-nameserver，避免 DNS 回环。')
         elsif default_proxy_servers.any? && (''' + condition + ')')
    return replace_once(text, '         if all_psn_proxied\n', '''         if all_psn_proxied && default_proxy_servers.empty?
            YAML.LOG_WARN('XR30: 节点 DNS 全部经代理，请核对解析回环。')
         elsif all_psn_proxied
''')


def patch_controller(text):
    # The live respect-rules toggle runs a separate Ruby snippet via SYS.call.
    # Abort before YAML.dump, reload and UCI commit, rather than inject DNS.
    assignment = "config['dns']['proxy-server-nameserver'] = ['114.114.114.114', '119.29.29.29', '8.8.8.8', '1.1.1.1']"
    text = replace_once(text, assignment, 'exit 2')
    anchor = '\t\tlocal ruby_result = SYS.call(ruby_cmd)\n'
    return replace_once(text, anchor, anchor + '''		if setting == "respect_rules" and ruby_result == 2 then
			HTTP.status(400, "Set proxy-server-nameserver before enabling respect-rules")
			return false
		end
''')


def patch_settings(text):
    # The upstream one-click repair changes noresolv, clears recovery state and
    # writes public nameservers when WAN is down. Retain explicit restart only.
    text = splice(text, 'o = s:taboption("dns", Button, "dnsmasq_fix",',
                  'o = s:taboption("dns", Flag, "enable_custom_domain_dns_server",', '''o = s:taboption("dns", Button, "dnsmasq_fix", "XR30 · DNS 检查")
o.description = '启用前请明确设置 nameserver 和 default-nameserver，按需设置 proxy-server-nameserver。' ..
    '检查重定向与其他 DNS 服务的 53 端口，避免上游互指。停用后如解析异常，先核对 WAN 和 ' ..
    '<a href="' .. DISP.build_url("admin", "network", "dhcp") .. '">DHCP/DNS</a>，不会自动写入公网 DNS。'
o.inputtitle = "按现有配置重启 dnsmasq"
o.inputstyle = "reload"
o.write = function(self, section)
    if uci:get("openclash", "config", "enable") ~= "0" or uci:get("openclash", "config", "redirect_dns") ~= "0" then
        return self:add_error(section, "invalid", "请先停用 OpenClash，确认 DNS 已恢复。")
    end
    if SYS.call("/etc/init.d/dnsmasq enabled && /etc/init.d/dnsmasq restart") ~= 0 then
        return self:add_error(section, "invalid", "dnsmasq 已禁用或重启失败，请检查服务状态。")
    end
    HTTP.redirect(DISP.build_url("admin", "services", "openclash", "settings"))
end

''')
    text = replace_once(text, 'o.default = "114.114.114.114"\no.placeholder = translate("114.114.114.114 or 127.0.0.1#5300")',
                        'o.rmempty = false\no.placeholder = "127.0.0.1#5300"')
    # Keep the ordinary UCI port field, not the side effect of rewriting nginx.
    return splice(text, 'local cn_port_write = o.write\n', 'o = s:taboption("dashboard", Value, "dashboard_password")', '\n')


def patch_domain(text):
    text = patch_dnsmasq_dir(text)
    return splice(text, '   [ -z "$custom_domain_dns_server" ] && {\n',
                  '   if [ -s "/etc/openclash/custom/openclash_custom_domain_dns.list" ]; then', '''   case "$custom_domain_dns_server" in
      ''|*[[:space:]]*) LOG_ERROR "XR30: 分域 DNS 未配置，未写入转发规则。"; del_lock; exit 1 ;;
   esac

''')


def patch_watchdog(text):
    return replace_once(text, 'uci -q del dhcp.@dnsmasq[-1].server', 'uci -q del dhcp.@dnsmasq[0].server')


def patch_config(text):
    # Keep the upstream choices in LuCI, but opt in per resolver on new installs.
    blocks = re.split(r'(?m)(?=^config )', text)
    presets = [i for i, block in enumerate(blocks) if block.startswith('config dns_servers\n')]
    require(len(presets) == 37, 'review OpenClash DNS presets')
    for i in presets:
        require(len(re.findall(r"(?m)^\s*option enabled '[01]'$", blocks[i])) == 1,
                'unexpected DNS preset switch')
        blocks[i] = blocks[i].replace("option enabled '1'", "option enabled '0'")
    return ''.join(blocks)


def oc_source(name):
    if name in (CONTROLLER, SETTINGS):
        return OC + 'luasrc/' + name.removeprefix('usr/lib/lua/luci/')
    return OC + 'root/' + name


def dns_validator():
    start, end = "ruby -ryaml -E UTF-8 -e '\n", "\n   ' \"$1\" \"$2\""
    shell = asset('openclash.sh')
    require(shell.count(start) == shell.count(end) == 1 and shell.index(start) < shell.index(end),
            'missing or ambiguous DNS validator')
    return shell.split(start, 1)[1].split(end, 1)[0]


def openclash_changes(root):
    changes = {}
    read_pinned(root, OC + 'root/usr/share/openclash/uci.sh', UCI_SHA)
    if sys.platform == 'linux':
        subprocess.run(['ruby', '-ryaml', '-c', '-'], input=dns_validator().encode(), check=True, timeout=20)
    for name, patch in [(INIT, patch_init), (DEFAULTS, patch_defaults), (YAML, patch_yaml),
                        (CONTROLLER, patch_controller), (CONFIG, patch_config), (SETTINGS, patch_settings),
                        (DOMAIN, patch_domain), (WATCHDOG, patch_watchdog)]:
        src = oc_source(name)
        original = read_pinned(root, src, ORIGINAL[name])
        patched = patch(original)
        require(sha256(patched.encode()).hexdigest() == PATCHED[name], f'OpenClash patch drift: {name}')
        if name in (INIT, DEFAULTS, YAML, DOMAIN, WATCHDOG):
            shell = patched
            if name == INIT:
                # MSYS Bash misparses the upstream ash `nft ... { $range }`
                # statements. Verify that entire function byte-for-byte instead.
                start, stop = '\nset_firewall()\n', '\nrevert_firewall()\n'
                firewall = original[original.index(start):original.index(stop)]
                require(firewall in patched, 'unexpected OpenClash firewall change')
                shell = splice(patched, start, stop)
            subprocess.run(['bash', '-n'], input=shell.encode(), check=True, timeout=20)
        if sys.platform == 'linux':
            # Check the full scripts with the target's shell family on the
            # build host, before make. Never run the scripts being packaged.
            if name in (INIT, YAML, DOMAIN, WATCHDOG):
                subprocess.run(['busybox', 'ash', '-n'], input=patched.encode(), check=True, timeout=20)
            elif name in (CONTROLLER, SETTINGS):
                subprocess.run(['luac5.1', '-p', '-'], input=patched.encode(), check=True, timeout=20)
        changes[root / src] = patched
    return changes


def views(profile):
    for package, (view, digest) in VIEWS.items():
        if profile != 'baseline' and (package != 'adguardhome' or profile == 'full'):
            yield package, f'luci-static/resources/view/{view}.js', digest


def view_call(package, profile):
    return {
        'smartdns': 'xr30.smartdns(m, s, ' + ('true' if profile == 'full' else 'false') + ');',
        'adguardhome': 'await xr30.adguardhome(map);',
        'sqm': 'xr30.sqm(m, s);',
        'vnstat2': 'xr30.vnstat2(m);',
    }[package]


def patch_view(text, package, profile):
    text = replace_once(text, "'require view';", "'require view';\n'require xr30';")
    call = view_call(package, profile)
    anchor = 'return m.render();'
    if package == 'smartdns':
        # dhcp access belongs to a separate ACL. Preserve the existing status
        # poll, but missing permissions must not break the whole view.
        text = replace_once(text, "uci.load('dhcp'),", "L.resolveDefault(uci.load('dhcp'), []),")
        text = replace_once(text, "uci.load('dhcp');", "L.resolveDefault(uci.load('dhcp'), []);")
        anchor = '///////////////////////////////////////\n\t\t// advanced settings;'
    elif package == 'adguardhome':
        anchor = 'const rendered = await map.render();'
    return replace_once(text, anchor, call + '\n\t\t' + anchor)


def check_js(text):
    # Parse, never evaluate, the same kind of function body LuCI loads.
    subprocess.run(['node', '--check', '-'], input=('(function() {\n' + text + '\n});').encode(),
                   check=True, timeout=20)


def application_changes(root, profile):
    if profile == 'baseline':
        return {}
    require(profile in ('performance', 'full'), 'unknown application profile')
    changes = openclash_changes(root)
    read_pinned(root, VNSTAT_SRC, VNSTAT_SHA)
    read_pinned(root, 'feeds/packages/net/vnstat2/files/vnstat.init', VNSTAT_INIT_SHA)
    changes[root / VNSTAT_SRC] = VNSTAT
    changes[root / 'files' / HELPER] = asset('xr30.js')
    for package, view, digest in views(profile):
        name = f'feeds/luci/applications/luci-app-{package}/htdocs/{view}'
        changes[root / name] = patch_view(read_pinned(root, name, digest), package, profile)
    for path, text in changes.items():
        if path.suffix == '.js':
            check_js(text)
    return changes
