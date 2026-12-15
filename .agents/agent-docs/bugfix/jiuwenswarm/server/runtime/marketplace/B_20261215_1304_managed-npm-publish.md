---
id: B_20261215_1304_managed-npm-publish
title: Windows 桌面版插件上传找不到内置 npm CLI
type: B
author: EagleZhou
author_email: zhousai5@huawei.com
modules:
  - jiuwenswarm/server/runtime/marketplace
files:
  - jiuwenswarm/server/runtime/marketplace/linggan_plugin_publish.py
  - tests/unit_tests/server/marketplace/test_linggan_plugin_publish.py
designs: []
design_note: 沿用 Windows 安装脚本与现有发布契约，修正托管入口的路径解析。
---

# Windows 桌面版插件上传找不到内置 npm CLI

0.0.6 桌面版的插件发布在执行 `npm whoami` 前报错 `Could not locate the Node.js npm CLI`。安装脚本将启动器写入 `runtime/npm/bin`，上传器却在该目录下查找 `node_modules`。此前在本机创建的目录联接会掩盖故障。

按 [插件上传契约](../../../../../specs/jiuwenswarm/server/runtime/S_01_plugin-marketplace.md#灵感广场插件上传)，当命令搜索命中 `windows_npm_root()` 下的托管启动器时，从同一份 `global` 环境直接调用 Node 和 npm CLI。保留标准安装路径和原有参数传递方式，避免批处理再次解析参数。

Windows 源码回归覆盖上传器和授权模块，共 76 项通过。测试包括托管环境无系统 Node、缺少 Node 或 CLI 时停止、真实 npm 离线试发布。另用系统 npm 和桌面版随附的 Node、npm 与启动器副本，在含空格和 `&` 且无目录联接的隔离目录中运行 `publish --offline --dry-run --ignore-scripts`，两次 SHA-512 摘要均与源包一致。未向正式广场写入，未重打安装包。
