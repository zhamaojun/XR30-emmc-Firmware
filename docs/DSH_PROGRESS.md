# Development progress — evidence log

Date: 2026-11-13
Agent: DSH (baseline CI verified 2026-11-13)

## What is known
- Existing Star-Song-derived V3 overlay was delivered with static script checks in an earlier step.
- Current physical router is running the original author's 21.02 image on `cmcc,rax3000m-emmc`, p4 kernel 32MiB / p5 rootfs 2GiB.
- Baseline GitHub Actions build succeeded (run 43290704198, see evidence below); no router flash or hardware test is claimed.

## Session log (agent should append real results)
| Time | Branch / Commit | Action | Evidence / URL | Result | Next step |
| --- | --- | --- | --- | --- | --- |
| 2026-11-13 03:10 | main (local, pre-push) | Installed DSH overlay into `D:\Documents\DSH\XR30固件配置`, ran doctor + unit tests | doctor PASS; 5 tests OK | Baseline static checks pass | Fork + CI |
| 2026-11-13 03:16 | main `4b8cde3` | Pushed overlay to owner's fork `zhamaojun/Actions-rax3000z-emmc`; GitHub registered `build-xr30-custom.yml` | https://github.com/zhamaojun/Actions-rax3000z-emmc/commit/4b8cde358a936bf3c2a7bd17b0d89902f63766b6 | Workflow active in Actions | Dispatch baseline |
| 2026-11-13 03:19 | main `4b8cde3` | Dispatched `baseline`, `source_ref=ab766…` | https://github.com/zhamaojun/Actions-rax3000z-emmc/actions/runs/43289150610 | **FAILED** at `Generate profile config`: `ERROR: Forbidden packages still selected: docker, dockerd, iptables-mod-extra, iptables-mod-tproxy, kmod-ifb, kmod-ipt-nat, kmod-tun` | Fix package sets |
| 2026-11-13 03:27 | `feat/fix-baseline-package-sets` | Root cause: `kmod-ipt-nat` is a `firewall` base dependency, `kmod-ifb` is a `luci-app-eqos-mtk` dependency; author config left `luci-app-docker`, `v2raya`, `xray-core`, `zerotier` enabled, which pull `docker`/`dockerd`/`iptables-mod-*`/`kmod-tun`. Moved base deps to COMMON, removed leftover runtimes, added regression test | doctor PASS; 5 unit tests OK (baseline 464, performance 483, full 489 packages) | Local static verification passes | Rerun baseline CI |
| 2026-11-13 03:31 | `feat/fix-baseline-package-sets` `4f09722` | Baseline CI rerun #2 | https://github.com/zhamaojun/Actions-rax3000z-emmc/actions/runs/43290704198 | Config stage PASS; download PASS; compile in progress | Wait for images |
| 2026-11-13 03:50 | `feat/ci-size-gate-and-feed-evidence` | Added p4/p5 size gate (kernel 32 MiB, rootfs 2 GiB) to `verify_images.py`; workflow now records per-feed commit SHAs and uploads `feeds-shas.txt` / OpenClash SHA | doctor PASS; 9 unit tests OK | Size gate ready for artifact audit | Apply gate to baseline artifact when run completes |
| 2026-11-13 03:58 | `feat/ci-size-gate-and-feed-evidence` | Found duplicate OpenClash risk: luci feed ships 0.45.141-beta while `custom_prepare.sh` clones upstream 0.48.002 into `package/`. Workflow now removes the feed copy for performance/full so the package name is defined once | — | Prepared for performance profile | Validate during performance build |
| 2026-11-13 04:35 | main `531337c` | Baseline run #2 succeeded; artifact `xr30-baseline-2` downloaded and audited with the new size gate | https://github.com/zhamaojun/Actions-rax3000z-emmc/actions/runs/43290704198 | PASS: kernel 3,612,842 B ≤ 32 MiB, root 57,720,832 B ≤ 2 GiB; sysupgrade SHA256 `a77ecd98…`; manifest 427 packages | Dispatch performance |
| 2026-11-13 05:47 | main `ba9700a` | Performance run #3 succeeded; artifact `xr30-performance-3` downloaded and audited | https://github.com/zhamaojun/Actions-rax3000z-emmc/actions/runs/43302919486 | PASS: kernel 3,614,110 B ≤ 32 MiB, root 87,412,736 B ≤ 2 GiB; sysupgrade SHA256 `57fab6c1…`; manifest 471 packages; OpenClash `e553e82e…` | Dispatch full |
| 2026-11-13 07:25 | main `03cb0d4` | Full run #4 succeeded; artifact `xr30-full-4` downloaded and audited | https://github.com/zhamaojun/Actions-rax3000z-emmc/actions/runs/43314936466 | PASS: kernel 3,614,398 B ≤ 32 MiB, root 102,905,856 B ≤ 2 GiB; sysupgrade SHA256 `3e1ce2ec…`; manifest 493 packages; includes luci-app-store, adguardhome, tailscale, sqm/CAKE | All three profiles verified; flashing still NOT authorized |
| 2026-11-13 12:00 | `feat/independent-maintenance` | Independence from stopped upstream: removed `upstream` git remote; README/AGENTS/HANDOFF wording now states independent maintenance (author credited as history); added "future source re-pin" procedure to `docs/PREFLASH_REPORT.md` §8 | — | Local docs + remote config only; no build inputs changed | Owner-side: leave fork network + optional repo rename on GitHub |
| 2026-11-13 14:30 | `feat/custom-lan-ip` | Owner requested default LAN IP 192.168.2.1; added workflow input `lan_ip` (default `192.168.2.1`) with dotted-quad validation + fail-closed sed patch of `config_generate`; repo renamed to `XR30-emmc-Firmware` and fork network detached (owner, GitHub UI) | — | doctor PASS; 9 unit tests OK | Dispatch full rebuild with lan_ip=192.168.2.1 |
| 2026-11-13 16:15 | main `791d641` | Fixed LAN IP verification pattern (`ipad=${ipaddr:-"..."}` not `ipaddr='...'`); CI run 43382017385 succeeded; artifact `xr30-full-6` verified: SHA256 `992f99da…`, `lan-ip.txt` = 192.168.2.1 | https://github.com/zhamaojun/XR30-emmc-Firmware/actions/runs/43382017385 | PASS kernel 3,614,398 B / root 102,905,856 B; owner flashed via U-Boot, booted to `r0-ab766cb` | Post-flash menu review |
| 2026-11-13 18:40 | `feat/tailscale-agh-menus` | Post-flash UI gap work. Verified DiskMan deps were already complete (`parted`/`blkid`/`smartmontools` present) — earlier "smartctl missing" report was a package-name mistake. Added: `irqbalance` (performance+full), `luci-app-adguardhome` (kenzok8 pinned `8099fdd5…`, Lua/CBI, 21.02-compatible), in-tree `packages/luci-app-tailscale-lite` (Lua/CBI, because every upstream luci-app-tailscale is JS-view and needs 22.03+), plus `luci-app-statistics`/`vnstat2`/`watchcat`/`wol` | — | doctor PASS; 19 unit tests OK (incl. Lua structure check) | Rebuild full, reflash |

## 2026-11-13 source bump: ab766cb (2024-06) → 740103d (2026-09)
- Owner asked whether builds were still on an old base. They were: `ab766cb` is
  2024-06-13, upstream `openwrt-21.02` head is `740103d655bcee6da7bc3b49b1cfdfdee4cd5bb6`
  (2026-09-11) — 86 commits, 300 files.
- Pre-flight checks against 740103d before switching (all verified, not assumed):
  - eMMC DTS for our target still `max-frequency = <26000000>` ✅
  - kernel still 5.4 (`KERNEL_PATCHVER:=5.4`) ✅
  - device id/model unchanged (`cmcc,rax3000m-emmc`) ✅
  - DTS refactored into three layers; `mt7981-cmcc-rax3000m.dtsi` now only holds
    LEDs and includes `mt7981-cmcc-rax3000m-xr30.dtsi` (shared eth/gsw/hnat/xhci)
  - `patch_led.py` new-layout branch matched it exactly: 7/7 checks pass
    (now covered by `tests/test_upstream_dts_layout.py`)
- **Deliberate decision: keep target `cmcc_rax3000m-emmc`, do NOT switch to the
  new native `cmcc_xr30-emmc` target.** Upstream 740103d added that native target
  with white LED GPIO34 built in, but its DTS sets `max-frequency = <52000000>`
  (52 MHz) and `compatible = "cmcc,xr30-emmc"`. The author's own README warns
  52 MHz can cause eMMC I/O errors or a non-booting device on marginal flash,
  and this unit has always run 26 MHz. Switching would also change board_name
  away from what the device reports. So: newer source, same 26 MHz target,
  same board_name, LED handled by the existing patch.
- Workflow now pins the source by commit SHA (the default is that SHA) instead of
  cloning the moving branch head, so builds are reproducible.

## 2026-11-13 LuCI compatibility finding (why Tailscale needed an in-tree package)
- Upstream `luci-app-tailscale` (asvow v1.1.1–v1.2.6, gw826943555, whzhni1) all ship
  `htdocs/luci-static/resources/view/tailscale/*.js` using `'require view'; return view.extend({...})`.
  That is LuCI 22.03+ client-side rendering; the Lua-based LuCI in 21.02 cannot execute it,
  so the menu entry would appear but the page would render blank.
- asvow's page also defaults to `fw_mode = nftables`, while this firmware uses iptables.
- `luci-app-adguardhome` (kenzok8) is genuinely Lua/CBI (`"type": "cbi"` in its menu.d) and
  its README states 21.02 compatibility, so it is safe here. It must not bundle a second
  AdGuard Home binary → `INCLUDE_binary` stays disabled; the workflow greps for that switch.
- Consequence: the firmware now ships its own `luci-app-tailscale-lite` Lua page, and the
  build fails closed if any `.js` appears in it or if the AGH menu turns into `"type": "view"`.

## Build evidence — baseline (verified)
- Source SHA: `ab766cbcb0cc22a64e8bf816443bf3e1a56614bd`
- Package feeds SHAs (from `feeds.buildinfo`): `packages e09f3c7d1`, `luci 5829eabba5`, `routing a9e4310`, `telephony 920fbc5` (full 40-char SHAs were not captured by this run; the workflow now records them)
- Evidence gap (2026-11-13 audit): this run predates the size-gate/feed-recording workflow (`91a3772`), so its artifact lacks `feeds-shas.txt` and its `image-inventory.txt` has no `RESULT: PASS` line; the p4/p5 sizes below were verified locally with the current `scripts/verify_images.py`. Owner decided not to re-run baseline just for evidence.
- OpenClash SHA: n/a for baseline
- iStore SHA: n/a for baseline
- Profile: baseline
- CI URL: https://github.com/zhamaojun/Actions-rax3000z-emmc/actions/runs/43290704198 (success)
- First failed step / exact root cause (run #1): `Generate profile config` → `make defconfig` re-enabled base/author leftovers (fixed in `4f09722`)
- Image SHA256: `a77ecd983ae6071f7d36b8653e831fa5dc23e74ecea9410b34ba7a84e1a9138b` (sysupgrade)
- Kernel extracted bytes: `3,612,842`
- Root extracted bytes: `57,720,832`
- Supported devices metadata: target `cmcc_rax3000m-emmc`, model `CMCC RAX3000M eMMC version`, device `cmcc,rax3000m-emmc`
- Package manifest: `immortalwrt-mediatek-mt7981-baseline.manifest` (427 packages, in artifact)
- Version: `r0-ab766cb`
- Router flash: **NOT authorized**

## Build evidence — performance (verified)
- Source SHA: `ab766cbcb0cc22a64e8bf816443bf3e1a56614bd`
- Package feeds SHAs (`feeds-shas.txt`): `luci 5829eabba50ec0afa17d2ee486bc90dc15180c34`, `packages e09f3c7d1903cfe7f523e209ab3ec778013ba309`, `routing a9e43101bb726070cbf81b6225fc0625f4a4a5e5`, `telephony 920fbc5c0a2e4badf51bceff42e9a1e3eb693462`
- OpenClash SHA: `e553e82e01c697aefbe1555261a503f425e00ccd`
- iStore SHA: n/a for performance
- Profile: performance
- CI URL: https://github.com/zhamaojun/Actions-rax3000z-emmc/actions/runs/43302919486 (success)
- Image SHA256: `57fab6c1d529d5d6624d8f8f030c863e9cc2f0e04c6bf984ba19417c42752f89` (sysupgrade)
- Kernel extracted bytes: `3,614,110`
- Root extracted bytes: `87,412,736`
- Supported devices metadata: target `cmcc_rax3000m-emmc`, model `CMCC RAX3000M eMMC version`, device `cmcc,rax3000m-emmc`
- Package manifest: `immortalwrt-mediatek-mt7981-performance.manifest` (471 packages, in artifact)
- Included: `luci-app-openclash`, `luci-app-smartdns`, `wireguard-tools`, `docker`, `dockerd`
- Version: `r0-ab766cb`
- Router flash: **NOT authorized**

## Build evidence — full (verified)
- Source SHA: `ab766cbcb0cc22a64e8bf816443bf3e1a56614bd`
- Package feeds SHAs (`feeds-shas.txt`): `istore a97ace34f2da358a015b094d326bba2697697f2e`, `luci 5829eabba50ec0afa17d2ee486bc90dc15180c34`, `packages e09f3c7d1903cfe7f523e209ab3ec778013ba309`, `routing a9e43101bb726070cbf81b6225fc0625f4a4a5e5`, `telephony 920fbc5c0a2e4badf51bceff42e9a1e3eb693462`
- OpenClash SHA: `e553e82e01c697aefbe1555261a503f425e00ccd`
- iStore SHA: `a97ace34f2da358a015b094d326bba2697697f2e`
- Profile: full
- CI URL: https://github.com/zhamaojun/Actions-rax3000z-emmc/actions/runs/43314936466 (success)
- Image SHA256: `3e1ce2ec63b9318f04b16687cc72b5664446d9e13bbb7d39f482f93d37efc8a6` (sysupgrade)
- Kernel extracted bytes: `3,614,398`
- Root extracted bytes: `102,905,856`
- Supported devices metadata: target `cmcc_rax3000m-emmc`, model `CMCC RAX3000M eMMC version`, device `cmcc,rax3000m-emmc`
- Package manifest: `immortalwrt-mediatek-mt7981-full.manifest` (493 packages, in artifact)
- Verified selected: `luci-app-store`, `adguardhome`, `tailscale`, `luci-app-sqm`, `kmod-sched-cake`, `luci-app-openclash`, `docker`
- Version: `r0-ab766cb`
- Router flash: **NOT authorized**

## 2026-11-13 read-only full audit (no repo/device mutation during audit)
- Scope: git state, doctor + 9 unit tests, bash -n on all shell scripts, Python AST/import checks, artifact audit (SHA256 recompute, tar size gate, device ID, source/feed SHAs, manifest package presence/absence, kmod ABI), upstream DTS reconciliation at `ab766cb`, secret scan.
- All green except the fixed items below; full traffic-light table in `docs/PREFLASH_REPORT.md` §7.
- Fixes applied on `feat/audit-fixes-preflash-report`: `main` now tracks `origin/main` (was `upstream/main`); `patch_led.py` new-layout LED label unified to `rax3000m:white`; `docs/DSH_TASKS.md` checkboxes updated to verified state; baseline evidence gap documented; Phase 4 `docs/PREFLASH_REPORT.md` created.
- kmod note: `kmod-gpio-button-hotplug 5.4.255-3` and `kmod-conninfra 5.4.255+bbf588-1` are upstream package-release tags, NOT ABI drift (all kmods are kernel 5.4.255 builds).
- Still open (documented, not fixed): feeds/OpenClash follow branch heads (rebuilds drift; verified SHAs recorded but not pinned); author's legacy workflows keep `permissions: write-all` (manual dispatch only); baseline evidence gap (rerun declined by owner).

## 2026-11-21 default to full speed (owner decision), build 44766883186
- Owner, after a Waveform bufferbloat F grade (Download Active +435 ms): "满足正常使用就行了，我尽量多设备使用的时候不下载…按省心稳定优化". Shaping abandoned; bufferbloat in the download direction is accepted because the queue that matters is in the modem/ISP.
- Commit `83598a3` on `main`: `97-xr30-game-latency` renamed to `97-xr30-hardware-offload`; `fastpath` back to `mediatek_hnat` with all six sub-options written explicitly (they must be, because `turboacc.global.set=1` makes turboacc's own uci-defaults exit early); `sqm.wan.enabled='0'` with interface/overhead/rates precomputed; `tcpcca='bbr'` kept (router-local TCP only, i.e. the proxy's node connections); sysctl block unchanged.
- Guard behaviour inverted: tests and the CI step now require `fastpath='mediatek_hnat'`, require `sqm.wan.enabled='0'`, and FAIL the build if `fastpath='disabled'` or `sqm.wan.enabled='1'` appears. 33 unit tests, doctor PASS.
- Build `44766883186` (full, `lan_ip=192.168.2.1`, `source_ref=740103d…`) succeeded on `83598a38101a3f689196e8e34ee0a42c0ff57420`. Artifact `xr30-full-12`, 122,573,489 B, 221 entries.
- Verified artifact: image 61,195,043 B, SHA256 `f4beae1c7af731d4256300ba951ece95dd97994afbb00ab5f0b29b8cc8ea2191` (matches CI `sha256sums`); kernel 3,630,330 / root 57,555,968, inventory RESULT: PASS; `version.buildinfo` `r0-740103d`; 515 packages; kmods 165, all `5.4.284`, none off-version; `xr30-network-tuning 3.0.0-1`; `smartmontools 7.2-1` present (DiskMan menu blocker); docker/dockerd/containerd/dockerman/luci-lib-docker/irqbalance/tini/runc all absent; `lan-ip.txt` 192.168.2.1.
- Archived as `firmware/xr30-fullspeed-sysupgrade.bin`. NOT flashed; flashing requires separate owner approval.

## 2026-12-27 default LAN management address updated
- Owner requested the next router management address to be `192.168.88.1`.
- On feature branch `feat/xr30-lan-88`, the active custom workflow default `lan_ip`, legacy `scripts/diy.sh`, preinit IP/broadcast in `configs/rax3000z-emmc.config`, and user-facing documentation now use `192.168.88.1` / `192.168.88.255`.
- U-Boot's separate web interface reference at `192.168.1.1` remains unchanged; it is not the running firmware LAN address.
- Existing archived image `firmware/xr30-fullspeed-sysupgrade.bin` remains a historical `192.168.2.1` artifact and was not modified.

## 2026-12-28 offline review of four vendor images
- [Comparison, evidence, and proposed checks](XR30_VENDOR_REVIEW.md): four vendor archives vs local full-speed and legacy archives; no firmware, build, or router change. The existing LAN work is separate.
- The July vendor DTB and full-speed DTB differ only in eMMC maximum clock (52 vs 26 MHz). Retain native XR30, 26 MHz, factory calibration, and the current partition layout.
- Pending: reconcile historical RAM/board notes, tighten p5 from 2048 to 2000 MiB, check clean-install Wi-Fi defaults and first-match eMMC upgrade dispatch. Vendor B/C select NAND internally; D has conditional disk initialization. These are offline findings, not runtime tests.
- Verified locally: project doctor PASS; 34 existing unit tests OK. Cross-checked all six archive hashes, kernel/root lengths, FIT checks, fwtool metadata, board IDs, clocks and package counts. Reproduced the p5 guard gap with an input of 2,097,152,001 B; all six real samples fit even with the 1/8 MiB kernel/root reserves. No CI dispatch.

## 2026-12-28 · 方案 A：独立 OpenWrt 25.12.7 构建线（离线阶段）
- 本地分支 `feat/xr30-openwrt-2512`，基于 `0561902`，含之前的 LAN 变更及商家对比。保留 21.02 与旧镜像。新线来源 `shiyu1314/openwrt-source@10a032bd64de5ace04cc28f8ad6300e4173352d0`；[完整版本锁、来源与验收步骤](XR30_2512.md)。
- 目标 `cmcc,xr30-emmc`、Linux 6.12.122、mt_wifi 7.6.7.3。默认 LAN `192.168.88.1/24`，首启用网线；保留 26 MHz、GPIO34/35、原机校准和单 kernel/rootfs。p5 改按实测 2,097,152,000 B，两条线 p4/p5 分别预留 1/8 MiB。旧板名不作为新板名的别名。
- 已核实 5 个 feed 声明、18 个源文件指纹、三个档位的实际源码子集补丁与 YAML 步骤复用。31/55/71 是显式请求数，不是安装结果。Tailscale、AdGuard Home 按锁定 LuCI 源码检查菜单和 ACL、按文件树核对视图路径；DiskMan 对照参考镜像内菜单、权限和视图。未做浏览器登录或实机验证。
- 参考镜像 332 包、98 个 kmod 的内核依赖与其自身 ABI 一致，52 MHz 被预期拦截；5 份本地 21.02 归档通过结构、容量和 26 MHz 检查。可选 Mihomo 核心仅离线验哈希和 ELF 架构，默认不打包。
- 本地 doctor、`bash -n scripts/build_2512.sh`、52 项单测（34 原有 + 18 新增）和 `git -c core.whitespace=cr-at-eol diff --check` 通过。超大 kernel 用例输出的 FAIL 是预期拦截。
- 尚未运行 Linux `make defconfig`、完整编译或新工作流。下一步经机主确认后在干净 Linux 环境或机主仓库依次验证 baseline → performance → full。无新版镜像或成品 SHA-256；未提交、推送、发布或访问设备。

## 2026-12-29 · 25.12.7 首次 CI 与 MTK 驱动修复
- 经机主确认，提交 `db543cce1d5b187e65a9c53f22ba1843509a499e` 并推送到机主功能分支。[首次运行](https://github.com/zhamaojun/XR30-emmc-Firmware/actions/runs/52330655967/job/161848595185) 的 baseline 进入 Linux 编译，目标和 LAN `192.168.88.1` 正确；失败后其余两档跳过。证据 ZIP SHA-256 `419a641edd5c2e451b7220295313e87f2ba3b296f7f761512786d3c44801cc6c`，未生成成品。
- 首条致命错误是 `ap_cfg.c:29999` 缺少 `MgmtTxPwr`、`EpaFeGain`、`TxPwrDelta`。锁定的 `011-fix-wext-txpwr.patch` 无条件读取这些字段，原厂 7.6.7.3 `rtmp.h` 仅在 `MGMT_TXPWR_CTRL` 下定义它们。首轮 `selected-config.txt` 中 `MTK_WIFI_EAP_FEATURE=y` 但 `MTK_MGMT_TXPWR_CTRL` 未选。三档显式要求两者，`make defconfig` 后若丢失立即中止。未修改无线功率值、校准、eMMC 或首启策略。
- 首轮可选包的 Kconfig 递归提示与该编译错误分开记录；未选中涉及的六个包。改进 CI 首错筛选并保留有界日志尾部，避免忽略项和回显命令占满错误摘要。
- `9c4cd01` 本地 doctor 和 54 项单测通过。[第二次运行](https://github.com/zhamaojun/XR30-emmc-Firmware/actions/runs/52345376272/job/161899000082) 索引正常，但安装计划包含升级 69 包、新装 60 包，共下载 220 MB。Azure 镜像后段约 64 kB/s，45 分钟仍在下载，主动取消，未执行驱动编译。新版准备阶段仅显式请求缺包，依赖由 APT 解析；限制索引和下载时间，仅在获取失败时切换一次 Ubuntu 官方源，保留签名验证，安装不重试。
- `80a3dcf` [第三次运行](https://github.com/zhamaojun/XR30-emmc-Firmware/actions/runs/52354425985/job/161930093637) 依赖安装 60 秒，功率字段配置生效；baseline 停在 `ap_mgmt_assoc.c:3114` 的 `RoutingTabLookup` 未声明，后两档跳过。证据 ZIP SHA-256 `1e260cb2f47a1d65e35daa38526bc0f15d3c96ec9fec03b839f812c5121fb8bf`。
- 驱动源包 SHA-256 `b029d7b43c498193092dc6a3c857361c8835ce34bb306561c550ac0539784a78`，原始 `ap_mgmt_assoc.c:3086–3105` 在 WHNAT 与 FAST_NAT 下调用该函数，但 `routing_tab.h:138` 和 `routing_tab.c:397` 都受 `ROUTING_TAB_SUPPORT` 保护。`mt_wifi_ap/Makefile:590–618` 在 MAP 下提供宏和目标文件。本轮 MAP、MWDS 均未选。采用参考配置的 MAP 路径，校验 MAP 和它选择的五个开关，不关闭 WHNAT，不增加 Mesh 守护进程。
- `3e0a5c4` [第四次运行](https://github.com/zhamaojun/XR30-emmc-Firmware/actions/runs/52367126730/job/161973593755) 已选 MAP，首错为 `ap_cfg.c:12134` 对不完整的 `struct channel_list_basic` 取 `sizeof`；高两档跳过。证据 ZIP SHA-256 `0aa6d57553fb0815b4b3e43c72501e718d79321ec553f385d93041b0afd6793e`。
- 在校验过的驱动源包上回放 `020-fix-6ghz-channel-list.patch`：`OID_GET_CHANNEL_LIST` 受 BS 或 MAP 控制，`oid.h` 中的类型却受 `OFFCHANNEL_SCAN_FEATURE` 控制；`mt_wifi_ap/Makefile:899–900` 按选项定义该宏。第四轮配置未选此项，现三档均要求 `CONFIG_MTK_OFFCHANNEL_SCAN_FEATURE=y`，在请求和 defconfig 两处核对，不改频段、校准、默认无线开关或硬件加速。
- `555f61c` [第五次运行](https://github.com/zhamaojun/XR30-emmc-Firmware/actions/runs/52380384532/job/162019103442) 离信道扫描已选，基础版在 `ap_mgmt_assoc.c:2380` 报 `MAC_TABLE_ENTRY` 缺少 `profile`，高两档跳过。证据 ZIP SHA-256 `e162793f74ad7f4e3ab6ff19c63b306e5f5e195ba116e3322bbc00c03d7ffdce`。
- 驱动原始 `rtmp.h:4956` 的字段和 `ap_mgmt_assoc.c:2345` 的赋值均要求 MAP_R2，但后续读字段只要求 MAP。实际配置选了 MAP 而未选 R2，R3 因而不可见。按同版参考配置选择 R2 和 R3，前者解决该字段依赖，后者保持参考 MAP 功能组合，并非此报错的必要条件。仅变更驱动编译选项，不启动 Mesh、WPS 或额外服务；三档配置及 defconfig 后均检查。
- `cd0ae80` [第六次运行](https://github.com/zhamaojun/XR30-emmc-Firmware/actions/runs/52392242450/job/162059456354) 已通过 MAP 关联文件，基础版两个并行包报错，后两档跳过。证据 ZIP SHA-256 `d0f4a5129c89ad0e756879f699e37a88d442c874527b18c34db0baaf8437ec96`。
- 在 firewall4 `b6e5157527d361f99ad52eaa6da273cb0f2dfd59` 上重现 `999-02` 的 `Hunk #1 FAILED at 6`：`999-01` 把 fullcone 默认设成 0，第二个补丁的上下文仍是 1。同步上下文后两个原始补丁依序应用通过，fullcone、brcmfullcone、fullcone4、fullcone6 实际均为 0。
- `rt_profile.c:1613` 在独立的 `SNIFFER_RADIOTAP_SUPPORT` 默认开启时调用已移除的 `netif_rx_ni`。另两处调用受 `SNIFFER_SUPPORT` 控制。三档显式关闭这两个可选抓包路径；回放旧配置被拦截，仅关闭 Radiotap 后通过。未调整正常 AP、WHNAT 或分区策略。doctor、59 项单测、依赖脚本模拟测试通过。

## 2026-12-29 · 七轮故障复盘与编译前检查
- `03853b5` [第七次运行](https://github.com/zhamaojun/XR30-emmc-Firmware/actions/runs/52406187108/job/162106631900) 仍停在 baseline，后两档跳过。证据 ZIP SHA-256 `46785a0143c8f23a388e4e0e4ef0c623586ecafd07aa7b4e2cc34a66c9ae75e8`。`mt_cmd.c:2520:46: error: implicit declaration of function 'GET_MAX_PATH'`。第六轮的 fw4 和 `netif_rx_ni` 报错未再出现。
- 整体原因：精简驱动时只锁定部分功能，7.6.7.3 源码和配套补丁依赖的宏并未全部体现在 Kconfig 中。编译器先后遇到功率字段、路由表、信道类型、MAP R2 字段、旧内核 API、ATE 头文件六处问题。第二轮下载慢主动取消、第六轮 fw4 补丁上下文冲突是独立问题。高两档均未开始，不能归因于它们的插件或设备本身。
- 第七轮实际 `MTK_ATE_SUPPORT=y`、`MTK_WLAN_SERVICE` 未选，是上游的两个独立默认值。前者编入 `mt_cmd.c` 中的调用；后者才使 `rt_config.h` 引入 `agent.h` → `service_test.h` → `operation.h` → `net_adaption.h:158` 的宏和对应的头文件搜索路径。按同版参考同时选择二者，不伪造宏、不关闭编译器错误。
- 与 `shiyu1314/openwrt-rax3000m@b3511f2a8cad786cf397b1dd553e1bb08f7a4384` 的驱动子集逐项比对：相对第七轮的 87 项增加 10 项、关闭动态 PCIe ASPM，得到 96 项，按行排序无尾换行的 SHA-256 `68298355cd0618cdccbed6cf8017f187928b3d087f09ebddd306a7d5dca67090`。只有 WLAN_SERVICE 是本次缺少宏的直接修复；其余用于保持同版组合。未引入参考项目的多设备设置、用户脚本或默认登录设置。首启双频和通用 WPS 按键仍禁用。
- 编译前检查 22 个上游文件指纹；defconfig 与编译后均比对整组驱动配置。下载后在临时目录校验两份源包并依次回放 73 个无线补丁和 2 个 fw4 补丁，检查四个 FullCone 开关。保留阶段、错误摘要及有界日志尾部。
- 本地 doctor、65 项单测、Shell 语法与依赖安装模拟、忽略历史 CRLF 的空白检查通过。Windows 以 Python/Node 代替 GNU tar 解压，按真实顺序用 `patch -f -p1` 回放 75 个补丁通过。六份失败的 `selected-config.txt` 均被新检查拦截。上述检查不代替 Linux 实编、镜像验收或实机启动。旧满速归档哈希仍为 `f4beae1c7af731d4256300ba951ece95dd97994afbb00ab5f0b29b8cc8ea2191`。

## 2026-12-29 · 第八轮：OpenWrt 25.12.7 实编与离线复核

- [运行 52418668754，尝试 1](https://github.com/zhamaojun/XR30-emmc-Firmware/actions/runs/52418668754/attempts/1)，功能分支 `feat/xr30-openwrt-2512`，构建提交 `8d0169da03d5cac71b86d342b78385df7085ca8d`。复用已注册的 21.02 入口转到 `xr30_2512`，旧线的 `Compile` 按条件跳过。三档在独立 runner 串行执行，目标 `cmcc,xr30-emmc`，LAN `192.168.88.1/24`，不打包 Mihomo。
- 实际源码 `10a032bd64de5ace04cc28f8ad6300e4173352d0`；五个 feed 与附加来源见[版本锁](XR30_2512.md#版本锁)。镜像版本号 `r33553-be3d18fc70` 来自上游的 [version](https://github.com/shiyu1314/openwrt-source/blob/10a032bd64de5ace04cc28f8ad6300e4173352d0/version)，不是本次 checkout 的提交号。
- [baseline](https://github.com/zhamaojun/XR30-emmc-Firmware/actions/runs/52418668754/job/162148728731) 通过，耗时 1:05:49。Linux 回放 73 + 2 个补丁、编译及 SquashFS 检查全部通过。下载后检查实际配置：96 个活动驱动选项与同版参考零差异（第七轮差 11 项），含 ATE 和 WLAN_SERVICE；manifest 包含 `kmod-mt_wifi 6.12.122.7.6.7.3-r1`、HNAT、WARP 和 BBR。内核包 `6.12.122~756b88b0c1848d3403b0546893d9e5a8-r1`，182 包、33 个 kmod。
- baseline 本地复核：镜像 16,066,828 B，SHA-256 `5a4c92122c07989261a1a9c9b6090ec9224d40bc28b424a831f770b5f1b49db8`，kernel 4,661,440 B、root 11,401,216 B，DTB 26 MHz。证据 ZIP `af28422f2883c42170eb46e07444a8a14ad917370f4331431c1ab616a91df125`，审查 ZIP `431fff97430c7a922b328860882b760371c3fce79c3b9581f59cd8ad7f979af0`。均为离线结论。
- [performance](https://github.com/zhamaojun/XR30-emmc-Firmware/actions/runs/52418668754/job/162178938820) 通过，耗时 3:28:53。256 包、50 个 kmod，内核 `6.12.122~f061ea1bd708c78eed698aa868e9cc21-r1`。镜像 27,259,148 B，SHA-256 `56d63cd2065f551f64356636e0c4042076c83f3115b23b1a163b06cea545d397`，kernel 4,660,804 B、root 22,593,536 B，DTB 26 MHz。证据 ZIP `934837c103a4769a987f74f6ed68d3961046e5379d1462ed10fffb566d0772b1`，审查 ZIP `863a930f8a08630c4d5de903aa48f892e0f5a1c95511ab1da0f15b166db032e2`。
- [full](https://github.com/zhamaojun/XR30-emmc-Firmware/actions/runs/52418668754/job/162269486138) 在 2:15 的 `verify` 阶段停止，未编译。证据 ZIP `be34d725c443a3826e705f62a214ae4d9b7de01e615af11d58fe23a9219c3a65`。已核对商店源码提交；请求包含 `luci-app-store`，解析后只缺该显式包，`PACKAGE_TAR_XZ=y`，`PACKAGE_xz-utils` 未选。前两档的驱动故障未复现。
- 固定版本的 [iStore](https://github.com/linkease/istore/blob/326d21c5a9246f7828db4314349fb2483faf10b0/luci/luci-app-store/Makefile) 选择 [GNU tar](https://github.com/openwrt/packages/blob/68f46d5b72031fee03fb43cce1ec09899c4e7dc2/utils/tar/Makefile)，后者默认选择 [xz](https://github.com/openwrt/packages/blob/68f46d5b72031fee03fb43cce1ec09899c4e7dc2/utils/xz/Makefile)。`xz` 要求而非选择 `xz-utils`；[菜单生成器](https://github.com/shiyu1314/openwrt-source/blob/10a032bd64de5ace04cc28f8ad6300e4173352d0/scripts/package-metadata.pl#L145-L243) 向上递归传播该条件。仅 full 补选 `xz-utils`。预检在同一来源上额外解析一次去掉这行的配置，保留结果验证归因。检查商店依赖、菜单控制器、前端、任务服务、APK 文件及版本，不删除商店绕过验证。
- 高两档保留 Ruby 和 YAML，关闭可选的 YJIT，避免因此引入 `rust/host`，实际耗时以 CI 为准。项目自检、69 项单测、Shell 语法、依赖模拟和差异空白检查通过；本地配置测试用模拟解析器，真实对照由 Linux 运行。
