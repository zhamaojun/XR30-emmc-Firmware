# XR30 eMMC · ImmortalWrt 21.02 历史构建说明

> **本页仅供 21.02 历史版本回溯。** 原 `main` 的[源码快照](https://github.com/zhamaojun/XR30-emmc-Firmware/tree/backup/immortalwrt-21.02)基于 hanwckf `740103d`、Linux 5.4，21.02 已停止官方维护。当前主线为 [OpenWrt 25.12.7](README.md)，请使用[新版构建入口](README.md#手动构建)。两条线的配置、插件和内核模块不能混用。

## 使用方式

> 以下为历史接入步骤，仅供回溯。**当前直接使用本仓库即可**，无需再 fork 作者仓库。

1. ~~先 Fork：<https://github.com/Star-Song/Actions-rax3000z-emmc>~~（已停更，本项目自 2026-11-13 起独立维护，clone 本仓库即可）。
2. 本仓库已内置 `.github/workflows/build-xr30-custom.yml`、`scripts/*`、`docs/*`，以及 `configs/rax3000z-emmc.config` 和 `mt7981-cmcc-xr30-emmc.dtsi`。
3. GitHub → Actions → `XR30 eMMC - Custom ImmortalWrt (unverified)` → `Run workflow` → 首先选择 `baseline`。
4. `baseline` 成功后运行 `performance`，再运行 `full`。每个阶段都查看 Kconfig 检查、编译日志和 sha256 清单。
5. 请勿根据生成文件名直接刷机！必须核对实际 U-Boot、分区布局和镜像 header，再建立恢复方案。

## 三个构建配置

| Profile | 编入的功能 | 目标 |
|---|---|---|
| baseline | 原生 XR30、26 MHz、MTK HNAT、MTK eQoS、MTK TurboACC、UPnP、磁盘与网页管理 | 优先确认硬件基础 |
| performance | baseline + OpenClash 前端、SmartDNS、WireGuard、满速优化、可选 SQM/CAKE | 验证网络与整形依赖 |
| full | performance + AdGuard Home、Tailscale 轻量界面、iStore、统计和唤醒工具 | 验证完整组件 |

**设备树适配：** 21.02 满速线使用原生白灯 GPIO34 和 `scripts/patch_xr30_target.py`。`scripts/patch_led.py` 和旧 DTSI 仅作历史保留，不要用旧设备树覆盖新定义。

**满速线不用 Docker 和 irqbalance。** 高两档保留 BBR（本机 TCP）和 HNAT（直连转发），不叠加第二套通用流量卸载。

## 为什么要分阶段

- **iStore** 声明 21.02 需要 luci-compat，但商店的所有二进制包不保证与这套特殊内核/驱动兼容。
- **Tailscale** 的旧 packages feed 可能依赖过时的 Go 工具链；须以实际编译日志为准。
- **OpenClash** 官方包是管理前端，Mihomo 内核可能需首次运行后下载；不能认为在固件编译时已经完整内置内核。
- **AdGuard Home** 21.02 full 搭配固定版本第三方 LuCI 页面，复用服务端包；25.12.7 使用单独的 LuCI feed。
- **SQM** 高两档预配置 CAKE 但关闭，默认 HNAT 开启。不要同时启用两条路径。
- **OpenClash / AGH / SmartDNS** 不做“启动即自动改 53 端口”的预置配置。首次开机请按下面端口规划手动设定。

## DNS 规划（不要同时抢占 53）

建议先只启用 dnsmasq + SmartDNS 验证解析：dnsmasq 监听 LAN:53，转发至 SmartDNS 127.0.0.1:6053；SmartDNS 不单独占 53。然后再选用一个统一的入口，若要 AdGuard 统计每台客户端，建议 AGH 监听 LAN:53、dnsmasq 改至其他本地端口，AGH 上游 SmartDNS:6053、内网域名回查 dnsmasq，并检查 DHCP 配置和 DNS 回环。OpenClash 需要根据 TUN/透明代理模式决定是否接管 DNS，避免多个进程重定向 53。**此处仅为部署规划，CI 不会自动改动路由器配置。**

## NAT 与加速规划

- MTK HNAT 适合直连流量，**不要同时在同一转发路径启用通用 flow-offloading/shortcut-fe**。
- OpenClash 透明代理的部分流量将不使用普通 HNAT 快速路径；应测试分流/直连比例。
- MTK eQoS 与 SQM/CAKE 属不同整形路径；不要同时对同一 WAN 叠加整形。如果必须全流量 CAKE，测试时按需关闭 HNAT。
- UPnP 可以给同一 NAT 边界内的应用协商端口映射，但**不能自动穿透运营商 CGNAT**。
- 若有公网 IP，建议优先采用精确静态转发、UPnP（限可信网段）或 WireGuard/Tailscale；不要随意开放全端口或使用 DMZ。

## 持续维护要求

1. 21.02 的 `source_ref` 默认固定为 `740103d655bcee6da7bc3b49b1cfdfdee4cd5bb6`。保留每次构建的源码、OpenClash 和 feeds 提交号与 CI 日志。
2. 当前 overlay 中 OpenClash、iStore feed 默认跟随上游活动分支，**并未锁版本**。该方案是持续集成模板而非可重复编译发布流水线。
3. 一旦 `make defconfig` 无法选中任何必需包，立即中止，不允许静默生成缺少插件的“成功”固件。
4. 不推荐以 21.02 长期公开暴露 WAN 管理页面；优先评估更高版本、安全补丁及硬件兼容性。

## 资料

- 历史致谢（已停更）：<https://github.com/Star-Song/Actions-rax3000z-emmc>
- 上游源码：<https://github.com/hanwckf/immortalwrt-mt798x>
- OpenClash：<https://github.com/vernesong/OpenClash>
- iStore：<https://github.com/linkease/istore>
- SmartDNS：<https://github.com/pymumu/smartdns>
- 21.02 的历史构建及验收依据见[旧版报告](docs/PREFLASH_REPORT.md)。

## 重要：已经刷自定义 U-Boot 的路由器不要直接刷本项目镜像

后续满速版与 25.12.7 开发版都选用 `cmcc_xr30-emmc` 原生目标，把原始上限从 52 MHz 降至 26 MHz。早期 `ab766cb` 镜像使用 `cmcc,rax3000m-emmc`，与原生 `cmcc,xr30-emmc` 的设备标识不同。**如果当前审计板名和镜像不一致，停止升级。**

已添加 `docs/flash-safety-and-recovery.md`、`scripts/router_audit_readonly.sh` 和 `scripts/firmware_preflight.py`。这三个文件只做只读审计/离线预检，不会刷机。用户已刷自定义 U-Boot 但分区未知时，应先生成审计文件核对启动槽、分区容量与固件目标；否则不要执行 sysupgrade。

## 已获得实机审计：2026-11-13

当时运行 `ImmortalWrt 21.02-SNAPSHOT r20571-ab766cbcb0`，`board_name=cmcc,rax3000m-emmc`。GPT 的 p4 `kernel` 为 32 MiB，p5 `rootfs` 为 2000 MiB，p6 ext4 数据区约 55.1 GiB。当时 p6 未挂载，`/opt` 在 p5 overlay。详见[历史实机分区记录](docs/verified-device-layout.md)。
