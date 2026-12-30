# XR30 eMMC Firmware

中国移动 **RAX3000Z 增强版（XR30 eMMC）** 的 OpenWrt 25.12.7 定制固件构建项目。我们以有线游戏和远程访问为主要场景，默认保留硬件转发能力，不预设宽带限速。代理、DNS 过滤和队列管理按需启用，便于逐项排查网络问题。

[手动构建](https://github.com/zhamaojun/XR30-emmc-Firmware/actions/workflows/build-xr30-2512.yml) · [优化版构建记录](https://github.com/zhamaojun/XR30-emmc-Firmware/actions/runs/52574505963) · [开发与验收](docs/XR30_2512.md) · [实机测试清单](docs/testing.md) · [21.02 源码备份](https://github.com/zhamaojun/XR30-emmc-Firmware/tree/backup/immortalwrt-21.02)

> [!IMPORTANT]
> **三档均已编译并通过离线检查，尚未验证实机启动、无线、吞吐和满载延迟。** 仅面向原生板名 `cmcc,xr30-emmc` 的 eMMC 目标，不适用于 NAND 版。早期系统可能报告 `cmcc,rax3000m-emmc`，两者不互认。板名、引导或分区不符时请停止，不要强制升级。

## 选择版本

三档共用同一套硬件和网络默认值。按功能选择即可，`performance` 和 `full` 不代表实测速度更快。

| 档位 | 适合场景 | 主要功能（逐档增加） | 镜像 / 实装 APK |
|---|---|---|---:|
| `baseline` 基础版 | 日常路由、建立测速基准 | LuCI HTTPS、PPPoE、MTK 双频、HNAT、BBR、TurboACC、eQoS、iperf3 | 15.32 MiB / 182 |
| `performance` 性能版 | 组网、DNS 管理、流量整形 | OpenClash、SmartDNS、WireGuard、WOL、UPnP、SQM/CAKE、vnStat2 | 26.01 MiB / 256 |
| `full` 完整版 | 远程访问、广告过滤、磁盘管理 | Tailscale 和 AdGuard Home 的 LuCI 界面、DiskMan、iStore、ttyd、Watchcat、nlbwmon | 47.31 MiB / 339 |

大小和包数来自[第十轮构建](#构建记录与校验)的实际镜像。需要在 LuCI 管理 Tailscale 和 AdGuard Home 时选 **`full`**。三档均不预装 Docker 或 UU 客户端。

## 默认设置

| 项目 | 新装配置 |
|---|---|
| 平台 | MT7981 · `mediatek/filogic` · AArch64 · Linux 6.12.122 · APK · fw4/nftables |
| 存储与板级适配 | eMMC 26 MHz、8 位总线；白灯 GPIO34、红灯 GPIO35；沿用原机 `factory` 校准和 MAC 映射 |
| 网络 | `lan1` 至 `lan3` 为 LAN，`eth1` 为 WAN。LAN 默认 `192.168.88.1/24`，与 U-Boot 地址无关 |
| 无线 | MTK `mt_wifi` 7.6.7.3，WED/WARP；2.4 GHz 和 5 GHz 默认关闭 |
| 转发与限速 | 开启 MTK HNAT 和 BBR；关闭通用流量卸载、FullCone、eQoS 限速和 SQM |
| 服务（按所选档位） | 默认由 dnsmasq 处理 LAN DNS。OpenClash、UPnP 关闭；SmartDNS、AdGuard Home、ttyd、Watchcat 不自启；Tailscale 预设自启，尚未配对 |

**首次管理**：确认设备兼容并成功启动后，先断开 WAN，用网线连接 LAN1，优先通过 `https://192.168.88.1` 设置独立管理密码。自定义过 `lan_ip` 时使用构建时的地址。设置好无线名称、加密方式和密码后再启用双频，不向 WAN 开放管理页面。

**游戏与远程访问**：先用有线直连测试空闲、下载满载和上传满载时的延迟。BBR 作用于路由器本机的 TCP，不直接加速游戏 UDP。若多次测得满载延迟明显上升，再关闭 HNAT、保持 eQoS 限速关闭，单独对照测试 CAKE。UU 远程还要区分直连与中继，详见[测试方法](docs/testing.md#有线游戏与-uu-远程测试表)。

## 七项优化

以下改动已在 `performance` 和 `full` 的成品文件中核对，AdGuard Home 相关功能仅在 `full` 提供。[实现细节与使用限制](docs/XR30_2512.md#七项优化的使用差异)

| 优化 | 实际变化 |
|---|---|
| OpenClash 开机行为 | 已关闭且没有残留时跳过开机清理，避免无故重启 dnsmasq。实际停用或有残留时仍执行恢复。 |
| DNS 上游选择 | 新装不勾选 37 组预设。普通和快速启动都检查最终 YAML，缺少必要 DNS 时拒绝启动，不自动补入固定公网地址。示例、订阅和 WAN 仍可能指定公网 DNS。 |
| LuCI 管理服务 | OpenClash 首启不再默认修改或重载全局 uHTTPd、nginx。 |
| AdGuard Home 入口 | LuCI 增加内网独立管理台和系统启动项链接。按实际协议和端口访问，不自动启动服务。 |
| 流量统计 | vnStat2 新装只统计物理 WAN `eth1`，避免把 LAN、拨号口和物理口的流量重复相加。改口后需重新选择。 |
| DNS 冲突提醒 | 根据 dnsmasq、SmartDNS 和 AdGuard Home 的配置提示端口冲突和上游回环风险，不代替实时监听检查。 |
| SQM 防误限速 | 页面标明 `85000/10000 kbit/s` 是模板，启用时提醒核对实际带宽、出口与 HNAT，不自动修改速率。 |

## 手动构建

1. 在有运行权限的仓库打开 **Actions → [XR30 eMMC - OpenWrt 25.12.7 (offline review)](https://github.com/zhamaojun/XR30-emmc-Firmware/actions/workflows/build-xr30-2512.yml) → Run workflow**，分支选 `main`。新版入口无需填写 `source_ref`。
2. `profile` 表示构建到哪一档，默认 `baseline`。选 `full` 一次即可，工作流会按 `baseline → performance → full` 串行构建，每档使用独立的 Ubuntu 24.04 环境，前档失败则停止。
3. `lan_ip` 默认 `192.168.88.1`，可改为私有 `/24` 网段的主机地址。`bundle_core` 默认关闭，勾选后仅高两档打包固定版本的 arm64 Mihomo，不附订阅、节点或密钥。
4. 打开本次运行的 **Artifacts**。选择同一档位和尝试次数的两份工件，分别解压。工件保留 14 天，不自动发布到 Releases。

| 工件名 | 用途 |
|---|---|
| `xr30-2512-<档位>-offline-review-<次数>` | 已检查的 `.bin`、成品清单 `image-inventory.json` 和 `SHA256SUMS` |
| `xr30-2512-<档位>-evidence-<次数>` | 源码版本、构建配置、软件包清单、补丁摘要及诊断日志 |

## 构建记录与校验

[Actions #22 · 第十轮优化版](https://github.com/zhamaojun/XR30-emmc-Firmware/actions/runs/52574505963) 对应项目提交 [`ccbfc9e`](https://github.com/zhamaojun/XR30-emmc-Firmware/commit/ccbfc9e4f60933e97838761ccd502f2cf9596b50)，由当时的兼容入口调用新版工作流。该次三档均成功，`bundle_core=false`。后续电脑端预检和文档更新不改变这批镜像。

**三档的文件名完全相同**：`openwrt-mediatek-filogic-cmcc_xr30-emmc-squashfs-sysupgrade.bin`。先核对运行号和档位，再按[三档镜像摘要](docs/XR30_2512.md#第十轮镜像)核对解压后的镜像。在对应的 `offline-review` 目录中执行：

```sh
sha256sum -c SHA256SUMS
```

Windows PowerShell 可运行 `Get-FileHash -Algorithm SHA256 .\*.bin`。以下是 **#22 的 `xr30-2512-full-offline-review-1`** 中 `.bin` 的 SHA-256，大小 **49,613,068 字节**。不能用它校验 ZIP、其他档位或后续构建。

```text
41d7d0ef615d986b4e4f3e3e88f2cb2656f80e865e9d4b9afdad0f7ea44a9424
```

校验和只能核对文件内容。升级前还需核对实际启动链、[分区布局](docs/verified-device-layout.md)、近期只读记录和可恢复备份。预检按 TAR 内的 `kernel` 和 `root` 分别核算 p4、p5 容量，不能用整个归档大小判断。不要改写引导、分区表、原厂校准或 p6 数据区，不要整包恢复 21.02 的配置、IPK 或内核模块，也不要跨档混装 kmod。详见[电脑端预检与限制](docs/XR30_2512.md#验收清单)。

## 开发与维护

`main` 独立维护 XR30 的配置、补丁、构建和验收脚本。源码来自 [shiyu1314/openwrt-source 的 MTK 分支](https://github.com/shiyu1314/openwrt-source/tree/10a032bd64de5ace04cc28f8ad6300e4173352d0)，不是 OpenWrt 官方发布的成品。旧 `main` 原样保存在 [backup/immortalwrt-21.02](https://github.com/zhamaojun/XR30-emmc-Firmware/tree/backup/immortalwrt-21.02)，用于追溯旧版源码和配置，不含固件备份。

- **调整构建**：[版本锁](docs/XR30_2512.md#版本锁) · [档位与软件包](scripts/xr30_2512.py) · [MTK 驱动配置](configs/xr30-2512-mtk.config) · [应用补丁](scripts/tuning_2512.py)
- **检查构建**：[工作流](.github/workflows/build-xr30-2512.yml) · [构建脚本](scripts/build_2512.sh) · [源码预检](scripts/preflight_2512.py) · [成品检查](scripts/inspect_2512.py) · [回归测试](tests/)

构建前核对驱动选项、无线和防火墙补丁；构建后解析 FIT、设备树和 SquashFS，逐项比对实际安装的 APK、内核模块依赖、LuCI 菜单和启动链接。配置中选中软件包不等于成品已经安装，安装也不代表服务已启用。

## 致谢与许可

感谢 [OpenWrt](https://github.com/openwrt/openwrt)、[ImmortalWrt](https://github.com/immortalwrt/immortalwrt)、shiyu1314 及各驱动、LuCI 插件维护者。项目早期工作基于 Star-Song/Actions-rax3000z-emmc、[hanwckf/immortalwrt-mt798x](https://github.com/hanwckf/immortalwrt-mt798x) 和 [P3TERX/Actions-OpenWrt](https://github.com/P3TERX/Actions-OpenWrt)。

仓库构建脚本的许可见 [MIT License](LICENSE)。固件中的内核、驱动、软件包及其他第三方组件遵循各自的许可证。
