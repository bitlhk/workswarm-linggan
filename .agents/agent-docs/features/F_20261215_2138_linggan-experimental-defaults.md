---
id: F_20261215_2138_linggan-experimental-defaults
title: 灵感版默认开启轨迹诊断和 RSI
type: F
author: EagleZhou
author_email: zhousai5@huawei.com
modules:
  - jiuwenswarm/common
  - jiuwenswarm/resources
files:
  - jiuwenswarm/common/config.py
  - jiuwenswarm/common/linggan_config.py
  - jiuwenswarm/resources/editions/linggan.yaml
  - tests/unit_tests/common/test_linggan_config.py
  - docs/zh/desktop-sso.md
  - docs/en/desktop-sso.md
  - docs/zh/调试追踪.md
  - docs/en/DebugTrace.md
designs: []
design_note: 用户要求调整两个已有实验开关的默认值，复用现有配置迁移和设置入口，无独立设计。
---

# 灵感版默认开启轨迹诊断和 RSI

灵感版移除每次启动强制关闭 RSI 的配置，沿用通用模板的开启值。轨迹诊断及本地记录开关由发行版的 `defaults` 提供。已有配置无法区分用户主动关闭与旧版自动写入的关闭值，升级一律保留。只保存过一个轨迹开关的旧配置按通用模板补齐另一项，避免意外开启记录。远程上报和逆向工程沿用原有策略。

Windows 上运行灵感版配置、实验开关、轨迹存储配置、AgentOS 迁移和配置持久化五组测试，74 项通过。验证了新建配置、缺失项补齐、旧开关保留、重复启动及非灵感版隔离。未重新打包桌面端。
