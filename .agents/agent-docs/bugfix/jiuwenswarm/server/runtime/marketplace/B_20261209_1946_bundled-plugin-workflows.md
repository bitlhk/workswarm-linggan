---
id: B_20261209_1946_bundled-plugin-workflows
title: 插件创建与上传流程中的 EXE 依赖缺失和工作区路径问题
type: B
designs: []
design_note: 修复已发布插件脚本在桌面运行时的依赖和路径解析。
modules:
  - jiuwenswarm/server/runtime/marketplace
files:
  - jiuwenswarm/server/supervisor/worker_process.py
  - jiuwenswarm/resources/agent/workspace/skills/workswarm-builtin/references/capabilities/plugin-creator/SKILL.md
  - jiuwenswarm/resources/agent/workspace/skills/workswarm-builtin/references/capabilities/plugin-uploader/SKILL.md
  - scripts/jiuwenswarm.spec
  - scripts/verify_swarm_resources_bundle.py
  - tests/unit_tests/server/marketplace/test_plugin_editing.py
author: yansuqing
author_email: yansuqing@huawei.com
---

Windows 桌面后端的 EXE 运行环境缺少内置插件脚本所需的模块。创建与上传脚本作为资源文件分发，PyInstaller 仅分析后端入口时无法发现脚本的全部导入。构建清单现在显式声明编辑准备、灵感发布和广场标签三个模块，由 PyInstaller 收集它们的依赖。

按 ID 创建、校验和登记插件时，三个脚本原先自行拼出含 `domain/agent/workspace` 的路径。现在它们调用宿主的 `get_agent_workspace_dir()`，使用当前工作区。已有的显式路径校验和作者归属规则继续适用。

打包检查在冻结后的后端加载随包分发的脚本，核对目录和宿主登记位置一致。单测在独立工作区实际创建并登记插件，然后从宿主目录读取登记结果。两项检查都无需登录或上传测试包。

## 2026-12-13 复用启动 WorkSwarm 的运行环境

Windows 预发布版的创建和上传示例调用了 PATH 上的 `python3` 或 `python`，会选到缺少 `jiuwenswarm` 或 `openjiuwen` 的外部环境。源码启动的工作进程现在把当前解释器路径写入子进程的 `JIUWENSWARM_EXECUTABLE`。桌面版保留已有入口。两个 Skill 只按终端选择调用语法。

回归测试覆盖父进程残留路径、仓库外的工作目录和包含空格的路径。Windows 源码版与已安装的桌面后端使用 PowerShell，WSL2 Ubuntu 源码版使用 Bash。三组都用本机模拟身份完成创建、作者准备、真实加载、登记、本地升版和上传预览。首版 `1.0.0` 核对默认和指定标签，`1.0.1` 核对双标签。预览前后清单内容一致，未登录时预览失败。测试未向正式广场发包。
