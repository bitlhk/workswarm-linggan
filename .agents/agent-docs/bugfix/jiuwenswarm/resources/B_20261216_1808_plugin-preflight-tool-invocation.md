---
id: B_20261216_1808_plugin-preflight-tool-invocation
title: 插件热加载预检使用空参数触发工具执行
type: B
author: EagleZhou
author_email: zhousai5@huawei.com
modules:
  - jiuwenswarm/resources/agent/workspace/skills/workswarm-builtin/references/capabilities/plugin-creator
files:
  - jiuwenswarm/resources/agent/workspace/skills/workswarm-builtin/references/capabilities/plugin-creator/scripts/validate_plugin_hot_load_worker.py
  - tests/unit_tests/server/marketplace/test_linggan_plugin_publish.py
designs: []
design_note: 按已确认的插件预检行为修复，无独立设计。
---

# 插件热加载预检使用空参数触发工具执行

## 现象与根因

创建、上传和直接调用插件预检脚本时，L2 在获取工具实例后执行 `tool.invoke({})` 来检查返回值。空参数也能触发业务逻辑。例如 FRC 的场景列表查询可启动 Node 桥进程，进程工作目录位于待替换的插件包内，Windows 上可能妨碍目录改名。

## 修复与边界

按 [插件市场契约](../../../specs/jiuwenswarm/server/runtime/S_01_plugin-marketplace.md) 保留加载、实例获取、方法可调用性、MCP 重名、Rail 回调和卸载检查。预检不再执行工具来验证返回值。模块导入、构造器和回调仍可能产生副作用。

## 回归证据

Windows、Python 3.13，基线 `3647dd042`。测试工具在执行时向隔离工作区写入标记。修复前创建和上传预检均生成标记。修复后要求普通包和含 MCP 的包均完成真实绑定，且无标记。另以 FRC 1.0.2 隔离副本直接运行修复后的脚本，绑定 19 个工具及 1 个技能，未生成报告运行目录，预检后立即改名成功。未执行报告生成或远端发布。
