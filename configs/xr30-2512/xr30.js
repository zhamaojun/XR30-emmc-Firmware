'use strict';
'require baseclass';
'require rpc';
'require uci';
'require ui';

// Only request the relevant section type. No extra ACLs, service actions,
// OpenClash subscriptions or AdGuard Home YAML are needed for these hints.
const readSections = rpc.declare({
	object: 'uci', method: 'get', params: [ 'config', 'type' ],
	expect: { values: {} }, reject: true
});

function port(value) {
	return /^[1-9][0-9]{0,4}$/.test(String(value)) && Number(value) <= 65535 ? Number(value) : null;
}

function consoleURL(host, scheme, value) {
	// location.hostname is canonical, with brackets around an IPv6 literal.
	const v4 = /^(?:10\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01])|192\.168)\.\d{1,3}\.\d{1,3}$/;
	const ula = /^\[f[cd][a-f0-9]{2}:[a-f0-9:]+\]$/i;
	if (!port(value) || ![ 'http', 'https' ].includes(scheme) || !(v4.test(host) || ula.test(host)))
		return null;
	try {
		const url = new URL(`${scheme}://${host}:${value}/`);
		return url.hostname === host ? url.href : null;
	} catch (_) {
		return null;
	}
}

function note(map, heading, children) {
	const panel = E('div', { 'class': 'alert-message notice' }, [ E('strong', {}, [ heading ]), ...children ]);
	map.description = map.description ? E('div', {}, [ E('div', {}, map.description), panel ]) : panel;
}

function dnsmasqPorts(sections) {
	if (!sections.length)
		return null;
	const ports = sections.map(s => String(s.port) === '0' ? 0 : port(s.port ?? 53));
	return ports.includes(null) ? null : ports.filter(p => p !== 0);
}

function dnsHint(ports, proposed, auto, smart) {
	const p = port(proposed);
	if (!p)
		return '请填写 1–65535 的 DNS 端口。';
	const hints = [];
	if (ports == null)
		hints.push('无法读取 dnsmasq 端口，请手动核对。');
	else if (!ports.length)
		hints.push('dnsmasq 的 DNS 端口已设为 0，请确认另有 LAN 解析入口。');
	else if (ports.includes(p))
		hints.push(`dnsmasq 也配置了 ${p} 端口，同一地址上可能冲突。`);
	else
		hints.push(`dnsmasq 配置端口：${ports.join('、')}。`);
	if (auto != null) {
		if (auto)
			hints.push(p === 53 ? '自动配置会尝试关闭 dnsmasq 的 DNS 并接管 53。' :
				'自动配置会调整 dnsmasq 转发，请勿让 SmartDNS 再指回 dnsmasq。');
	} else if (smart && smart.some(s => s.enabled === '1' && port(s.port ?? 53) === p)) {
		hints.push(`已启用的 SmartDNS 配置也使用 ${p}，请核对绑定地址。`);
	} else if (!smart?.length) {
		hints.push('请另行核对 SmartDNS 端口。');
	}
	return hints.join(' ');
}

function dnsLinks() {
	return E('p', {}, [ '同一 LAN 地址只留一个 53 入口。检查 OpenClash 重定向，避免上游互指。',
		E('a', { href: L.url('admin', 'network', 'dhcp') }, [ '核对 DHCP/DNS' ]),
		'（按加载时的配置提示，不代表实际监听。）' ]);
}

return baseclass.extend({
	smartdns(map, section, full) {
		const ports = dnsmasqPorts(uci.sections('dhcp', 'dnsmasq'));
		const hint = E('p', { 'aria-live': 'polite' });
		const update = (enabled, p, auto) => {
			hint.textContent = (enabled === '1' ? '按当前设置启用：' : '若启用：') +
				dnsHint(ports, p ?? 53, String(auto ?? 1) === '1') +
				(full ? ' 同时核对 AdGuard Home 的 DNS 端口。' : '');
		};
		const fields = [ 'enabled', 'port', 'auto_set_dnsmasq' ];
		update(...fields.map(k => uci.get_first('smartdns', 'smartdns', k)));
		for (const field of fields)
			section.getOption(field).onchange = (ev, sid) => update(...fields.map(k => section.formvalue(sid, k)));
		note(map, 'XR30 · DNS 端口检查', [ hint, dnsLinks() ]);
	},

	async adguardhome(map) {
		const [ masq, smart ] = await Promise.all([
			L.resolveDefault(readSections('dhcp', 'dnsmasq'), {}),
			L.resolveDefault(readSections('smartdns', 'smartdns'), {})
		]);
		const ports = dnsmasqPorts(Object.values(masq));
		const protocol = E('select', { 'aria-label': '管理协议' }, [
			E('option', { value: 'http' }, [ 'HTTP' ]), E('option', { value: 'https' }, [ 'HTTPS' ])
		]);
		const input = (name, value) => E('input', { type: 'text', inputmode: 'numeric',
			'aria-label': name, size: 5, maxlength: 5, autocomplete: 'off', value });
		const web = input('管理端口', '3000');
		const dns = input('拟用 DNS 端口', '53');
		const open = E('a', { 'class': 'btn cbi-button-action', target: '_blank', rel: 'noopener noreferrer' },
			[ '打开独立管理台' ]);
		const target = E('p', { 'aria-live': 'polite' });
		const hint = E('p', { 'aria-live': 'polite' });
		const update = () => {
			const url = consoleURL(window.location.hostname, protocol.value, web.value);
			if (url) {
				open.href = url;
				open.removeAttribute('aria-disabled');
				target.textContent = `目标：${url} 请确认该端口属于 AdGuard Home。`;
			} else {
				open.removeAttribute('href');
				open.setAttribute('aria-disabled', 'true');
				target.textContent = '请用路由器的内网 IPv4 或 IPv6 ULA 地址访问 LuCI，并填写 1–65535 的管理端口。';
			}
			hint.textContent = dnsHint(ports, dns.value, null, Object.values(smart));
		};
		protocol.addEventListener('change', update);
		web.addEventListener('input', update);
		dns.addEventListener('input', update);
		update();
		note(map, 'XR30 · AdGuard Home 独立管理台', [
			E('p', {}, [ E('a', { href: L.url('admin', 'system', 'startup') }, [ '系统 → 启动项' ]),
				' 可管理服务。启动后按实际协议和端口打开；HTTP 3000 仅为首次向导候选。限可信内网，勿开放 WAN。' ]),
			E('p', {}, [ '管理协议 ', protocol, ' 管理端口 ', web, ' ', open ]), target,
			E('p', {}, [ '拟用 DNS 端口 ', dns, ' 仅检查冲突；上述输入不会保存或改动服务。' ]),
			hint, dnsLinks(), E('p', {}, [ '默认工作目录位于临时存储，重启后历史记录可能丢失；请与配置文件分开备份。' ])
		]);
	},
	vnstat2(map) {
		note(map, 'XR30 · WAN 流量统计', [ E('p', {}, [
			'新装只统计物理 WAN（eth1）。若改口或需按 PPPoE 统计，请改选实际接口，避免和物理口、br-lan 重复相加。',
			'初次采样需等待。硬件加速可能影响计数，临时数据库重启后可能丢失。'
		]) ]);
	},

	sqm(map, section) {
		const warning = '85000/10000 kbit/s 是模板，不是测速结果。满速优先请保持 SQM 关闭。';
		note(map, 'XR30 · 启用整形前', [ E('p', {}, [ warning ]), E('p', {}, [
			'仅在满载延迟明显时单独测试 CAKE。先关闭 HNAT 和 eQoS 限速，确认实际 WAN 出口（eth1 或拨号接口）。',
			'上下行分别按稳定实测 Mbps × 1000 × 90% 起步，填 0 只关闭对应方向。'
		]) ]);
		section.getOption('enabled').onchange = (ev, sid, value) => {
			if (value !== '1')
				return;
			const rates = [ 'download', 'upload' ].map(k => String(section.formvalue(sid, k)));
			const template = rates[0] === '85000' || rates[1] === '10000';
			ui.addNotification(null, E('p', {}, [ template ? warning : '请检查上下行限速和单位。',
				' 保存前核对出口，避免与 HNAT 或 eQoS 叠加。' ]), 'warning');
		};
	}
});
