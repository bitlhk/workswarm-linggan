---
id: B_20261215_1821_plugin-upload-mcp
title: 上传已有插件时误报 MCP 声明
type: B
author: yansuqing
author_email: yansuqing@huawei.com
modules:
  - jiuwenswarm/common
  - jiuwenswarm/server/runtime/marketplace
files:
  - jiuwenswarm/common/plugin_upload_mcp.py
  - jiuwenswarm/server/runtime/marketplace/linggan_plugin_publish.py
  - jiuwenswarm/resources/agent/workspace/skills/workswarm-builtin/references/capabilities/plugin-creator/scripts/validate_plugin.py
  - jiuwenswarm/resources/agent/workspace/skills/workswarm-builtin/references/capabilities/plugin-creator/scripts/validate_plugin_hot_load_worker.py
  - jiuwenswarm/resources/agent/workspace/skills/workswarm-builtin/references/capabilities/plugin-uploader/SKILL.md
  - tests/unit_tests/server/marketplace/test_linggan_plugin_publish.py
designs: []
design_note: 修正上传流程误用插件创建约束的问题，沿用现有插件格式和发布协议。
---

# 上传已有插件时误报 MCP 声明

## 触发条件和影响

在 release-linggan 的 776a7718b 上，已有插件的 manifest.json 包含非空 mcps 时，按 plugin-uploader 的指令运行默认创建校验，L1 会要求移除 mcps 和相关目录。即使插件此前已经在本机正常使用，首次上传、制作副本后上传和更新版本都会遇到这条建议。校验器只输出提示。若执行者据此改包，再发布的插件就可能缺少原有工具。

## 修复和验证

依据 [插件市场契约](../../../../specs/jiuwenswarm/server/runtime/S_01_plugin-marketplace.md)，上传流程使用单独的 --for-upload 参数。默认创建校验继续限制 MCP 生成。独立校验进程没有桌面运行时的连接上下文，因此先用 Harness 解析完整归档，仅在临时测试副本中热加载其余组件。对外发布时从原插件重新打包并复查配置，临时测试副本不会成为上传源。

Windows、Python 3.11、项目锁定的 agent-core 下，用包含三个 HTTP MCP 的本地插件复现 L1 错误。修复后上传模式通过，默认创建模式仍拒绝。test_linggan_plugin_publish.py 在隔离 registry 中核对首发和更新的内层 ZIP，逐项比较 mcps 并对比引用文件字节。配置错误在 npm 调用前停止。test_plugin_encoding.py 和 test_plugin_editing.py 覆盖编码、插件副本和加载行为。

校验不探测远端 MCP 的连通性、账号权限或可用工具。没有线上发布。已经缺少声明的历史版本仍需使用原始完整插件重新发布。
