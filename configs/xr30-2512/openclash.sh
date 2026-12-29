# Included in the pinned init script. Only boot() may take this shortcut.
xr30_clean_boot() {
   local flag path confdir="${DNSMASQ_CONF_DIR:-/tmp/dnsmasq.d}"
   command -v pidof >/dev/null && command -v procd_running >/dev/null || return 1
   [ "$(uci_get_config enable)" = 0 ] || return 1
   uci -q get 'openclash.@overwrite[0]' >/dev/null && return 1
   for flag in redirect_dns cachesize_dns filter_aaaa_dns; do
      [ "$(uci_get_config "$flag")" = 0 ] || return 1
   done
   for path in /var/etc/openclash.include /tmp/openclash.change \
      "$confdir"/dnsmasq_openclash_*.conf; do
      [ ! -e "$path" ] && [ ! -L "$path" ] || return 1
   done
   if [ -e "$CRON_FILE" ] || [ -L "$CRON_FILE" ]; then
      if grep -Eq '#openclash-(cron-task|overwrite-download)' "$CRON_FILE" 2>/dev/null; then
         return 1
      else
         [ "$?" = 1 ] || return 1
      fi
   fi
   pidof clash >/dev/null 2>&1 && return 1
   procd_running openclash >/dev/null 2>&1 && return 1
   procd_running openclash-watchdog >/dev/null 2>&1 && return 1
   return 0
}

# config_load supplies real section IDs, not the display name @dnsmasq[0].
xr30_save_servers() {
   local count server
   [ -z "$xr30_first_masq" ] || return 0
   xr30_first_masq="$1"
   config_get count "$1" server_LENGTH
   if [ -n "$count" ]; then
      config_list_foreach "$1" server save_dnsmasq_server
   else
      config_get server "$1" server
      [ -z "$server" ] || save_dnsmasq_server "$server"
   fi
}

# Restore the saved UCI policy, not file contents. An empty or not-yet-created
# resolver file is valid before the WAN comes up. Missing options stay unset.
xr30_restore_resolver() {
   local opt value
   for opt in "$@"; do
      value=$(uci -q get "openclash.config.dnsmasq_$opt")
      if [ -n "$value" ]; then
         uci -q set "dhcp.@dnsmasq[0].$opt=$value"
      else
         uci -q delete "dhcp.@dnsmasq[0].$opt"
      fi
      uci -q delete "openclash.config.dnsmasq_$opt"
   done
}

# Check the effective file *after* custom overrides, also on quick start. A
# missing key would otherwise select Mihomo's own built-in public resolvers.
xr30_check_dns() {
   if [ "$2" = 1 ] && [ "$(uci_get_config enable_custom_domain_dns_server)" = 1 ]; then
      case "$(uci_get_config custom_domain_dns_server)" in
         ''|*[[:space:]]*) LOG_ERROR "XR30: 请填写分域 DNS 服务器，或关闭分域解析。"; return 1 ;;
      esac
   fi
   ruby -ryaml -E UTF-8 -e '
      dns = YAML.safe_load(File.read(ARGV.fetch(0)), aliases: true).fetch("dns")
      exit 1 unless dns.is_a?(Hash)
      exit(ARGV[1] == "0" ? 0 : 1) if dns["enable"] == false
      required = %w[nameserver default-nameserver]
      if dns["respect-rules"].to_s == "true" || !dns["proxy-server-nameserver-policy"].to_a.empty?
         required << "proxy-server-nameserver"
      end
      valid = required.all? do |key|
         entries = dns[key]
         entries.is_a?(Array) && !entries.empty? && entries.all? { |s| s.is_a?(String) && !s.strip.empty? }
      end
      exit(valid ? 0 : 1)
   ' "$1" "$2" >/dev/null 2>&1
}
