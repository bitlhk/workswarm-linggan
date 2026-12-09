---
id: B_20261209_1946_bundled-plugin-workflows
title: 便携版插件编辑上传缺少依赖且创建目录与宿主不一致
type: B
designs: []
design_note: 修复已发布插件脚本在桌面运行时的依赖和路径解析。
modules:
  - jiuwenswarm/server/runtime/marketplace
files:
  - scripts/jiuwenswarm.spec
  - scripts/verify_swarm_resources_bundle.py
  - tests/unit_tests/server/marketplace/test_plugin_editing.py
author: yansuqing
author_email: yansuqing@huawei.com
---

Windows 桌面运行内置插件创建和上传脚本时，脚本作为资源文件随包分发。PyInstaller 无法从后端入口推断这些脚本使用的全部模块。构建清单现在声明编辑准备、上传和广场标签三项入口，由 PyInstaller 递归收集它们的依赖。

按 ID 创建、校验和登记插件时，三个脚本原先自行拼出含 `domain/agent/workspace` 的路径。现在它们调用宿主的 `get_agent_workspace_dir()`，使用当前工作区。已有的显式路径校验和作者归属规则继续适用。

打包检查在冻结后的后端加载随包分发的脚本，核对目录和宿主登记位置一致。单测在独立工作区实际创建并登记插件，然后从宿主目录读取登记结果。两项检查都无需登录或上传测试包。
