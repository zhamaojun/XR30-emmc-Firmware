// No browser, router or LuCI checkout required. Only run our own view helper.
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const source = fs.readFileSync(path.join(__dirname, '../configs/xr30-2512/xr30.js'), 'utf8');

function E(tag, attrs = {}, children = []) {
	const nodes = Array.isArray(children) ? children : [children];
	return {
		tag, ...attrs, children: nodes, handlers: {},
		value: tag === 'select' ? nodes[0].value : attrs.value,
		addEventListener(event, fn) { this.handlers[event] = fn; },
		setAttribute(name, value) { this[name] = value; },
		removeAttribute(name) { delete this[name]; },
		change(value) {
			this.value = value;
			this.handlers[tag === 'select' ? 'change' : 'input']();
		}
	};
}
const walk = node => typeof node === 'string' ? [node] : [node, ...node.children.flatMap(walk)];
const text = node => walk(node).map(n => typeof n === 'string' ? n : n.textContent).join('');

function fixture(hostname, dhcp, smart) {
	const calls = [], notifications = [], controls = {};
	const map = { description: 'original' };
	const section = {
		getOption(name) { return controls[name] ??= {}; },
		formvalue(sid, name) { assert.equal(sid, 'first'); return smart[name]; }
	};
	const window = { location: { hostname } };
	const api = vm.runInNewContext(`(function() {\n${source}\n})()`, {
		E, URL, window, baseclass: { extend: o => o },
		L: { url: (...parts) => '/' + parts.join('/'), resolveDefault: (p, fallback) => p.catch(() => fallback) },
		ui: { addNotification: (_, node, type) => notifications.push([text(node), type]) },
		uci: {
			sections(conf, type) { assert.equal(conf + '/' + type, 'dhcp/dnsmasq'); return dhcp || []; },
			get_first(conf, type, field) { assert.equal(conf + '/' + type, 'smartdns/smartdns'); return smart[field]; }
		},
		rpc: { declare(spec) {
			assert.equal(spec.object + '/' + spec.method, 'uci/get');
			assert.deepEqual([...spec.params], ['config', 'type']);
			return async (conf, type) => {
				calls.push(conf + '/' + type);
				if (!dhcp) throw Error('access denied');
				return conf === 'dhcp' ? dhcp : { first: smart };
			};
		} }
	});
	return { api, map, section, controls, calls, notifications, window, contents: () => text(map.description) };
}

function smartdns() {
	const values = { enabled: '0', port: '53', auto_set_dnsmasq: '1' };
	const f = fixture('', [{}, { port: '6053' }], values);
	f.api.smartdns(f.map, f.section, false);
	assert.match(f.contents(), /original.*若启用.*可能冲突.*接管 53/);
	assert.doesNotMatch(f.contents(), /AdGuard Home/);
	for (const [key, value, expected] of [
		['enabled', '1', /按当前设置启用/], ['port', '6053', /6053 端口.*冲突.*请勿/],
		['port', '5353', /53、6053/], ['port', '65536', /1–65535/], ['port', '53', /接管/],
		['auto_set_dnsmasq', '0', /可能冲突/]
	]) {
		values[key] = value;
		f.controls[key].onchange({}, 'first', value);
		assert.match(f.contents(), expected);
	}
	assert.doesNotMatch(f.contents(), /接管/);
	assert.deepEqual(f.calls, []);
	for (const [dhcp, expected] of [[null, /无法读取/], [[{ port: '0' }], /已设为 0/], [[{ port: 'bad' }], /无法读取/]]) {
		const other = fixture('', dhcp, {});
		other.api.smartdns(other.map, other.section, true);
		assert.match(other.contents(), expected);
		assert.match(other.contents(), /AdGuard Home/);
	}
}

async function adguardhome() {
	const f = fixture('192.168.88.1', [{}], { enabled: '1', port: '6053' });
	await f.api.adguardhome(f.map);
	const nodes = walk(f.map.description);
	const field = name => nodes.find(n => n['aria-label'] === name);
	const link = nodes.find(n => n.target === '_blank');
	assert.equal(link.href, 'http://192.168.88.1:3000/');
	assert.equal(link.rel, 'noopener noreferrer');
	assert.ok(nodes.some(n => n.href === '/admin/system/startup'));
	assert.match(f.contents(), /首次向导候选.*可能冲突/);
	field('拟用 DNS 端口').change('6053');
	assert.match(f.contents(), /SmartDNS 配置也使用 6053/);
	field('管理协议').change('https');
	field('管理端口').change('8443');
	assert.equal(link.href, 'https://192.168.88.1:8443/');
	for (const port of ['0', '65536', '1.5', '-2', '8080/x', '3@host', ' 80', '']) {
		field('管理端口').change(port);
		assert.equal(link.href, undefined);
		assert.equal(link['aria-disabled'], 'true');
	}
	field('管理端口').change('65535');
	assert.ok(link.href.endsWith(':65535/'));
	field('管理协议').change('file');
	assert.equal(link.href, undefined);
	for (const host of ['10.1.2.3', '172.31.255.1', '[fd12::1]', '[fc00::1]']) {
		f.window.location.hostname = host;
		field('管理协议').change('https');
		assert.equal(link.href, `https://${host}:65535/`);
	}
	for (const host of ['router.lan', '127.0.0.1', '172.32.0.1', '203.0.113.1', '192.168.1.1@host', '[2001:db8::1]']) {
		f.window.location.hostname = host;
		field('管理端口').change('3000');
		assert.equal(link.href, undefined);
	}
	assert.deepEqual(f.calls, ['dhcp/dnsmasq', 'smartdns/smartdns']);
	const denied = fixture('10.0.0.1', null, {});
	await denied.api.adguardhome(denied.map);
	assert.match(denied.contents(), /original.*10\.0\.0\.1:3000.*无法读取.*另行核对 SmartDNS/);
}

function traffic() {
	const rates = { download: '85000', upload: '10000' };
	const f = fixture('', [], rates);
	f.api.sqm(f.map, f.section);
	assert.match(f.contents(), /保持 SQM 关闭.*HNAT.*eQoS.*90%.*填 0/);
	const change = value => f.controls.enabled.onchange({}, 'first', value);
	change('0');
	assert.equal(f.notifications.length, 0);
	change('1');
	rates.download = '300000';
	change('1');
	rates.upload = '40000';
	change('1');
	assert.deepEqual(f.notifications.map(([s, type]) => [s.includes('模板'), type]),
		[[true, 'warning'], [true, 'warning'], [false, 'warning']]);
	const stats = fixture('', [], {});
	stats.api.vnstat2(stats.map);
	assert.match(stats.contents(), /original.*eth1.*PPPoE.*重复.*重启/);
}

async function main() {
	smartdns();
	await adguardhome();
	traffic();
}
main().catch(err => { console.error(err); process.exitCode = 1; });
