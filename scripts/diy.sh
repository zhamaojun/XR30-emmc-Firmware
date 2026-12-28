#!/bin/bash

# 更改系统默认 LAN 管理地址为 192.168.88.1。
# 主工作流通过 lan_ip 输入执行同样的 fail-closed 校验。
sed -i 's/192.168.1.1/192.168.88.1/g' package/base-files/files/bin/config_generate
