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
  - jiuwenswarm/agents/harness/common/tools/command_tools.py
  - jiuwenswarm/agents/harness/common/tools/bash_tool_safety.py
  - tests/unit_tests/agents/test_bash_tool_safety.py
  - jiuwenswarm/common/builtin_skills.py
  - jiuwenswarm/resources/agent/workspace/skills/workswarm-builtin/references/capabilities/plugin-creator/scripts/validate_plugin_hot_load_worker.py
  - tests/unit_tests/test_builtin_catalog.py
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

## 2026-12-13 防止插件校验日志阻断升级

在 `plugin-creator/scripts` 下启动校验时，真实加载子进程继承了该目录。openJiuwen 默认配置把相对日志目录拼接了两次，产生 `scripts/logs/logs/` 下的七个日志文件。验收目录中创建和上传能力的 16 个原文件与 0.0.3 安装包逐字节相同，但创建能力的目录摘要已改变，升级因此跳过它。

校验进程在加载 Runner 前按会话工作区的绝对路径配置日志。目录升级只对两个插件能力中七个已确认的相对路径作例外，替换前把历史日志复制进暂存目录。旧版默认目录和验收目录的副本各升级两次，两个能力都更新，七个旧日志内容不变。手改的 SKILL.md 和新增的其他日志仍能阻止覆盖。

## 2026-12-13 普通对话终端的工作区传递

在 Windows 0.2.10-linggan-0.0.4 上通过聊天创建、注册和两次上传预览均成功。真实加载校验没有改动旧日志，也没有在已绑定的会话工作区创建日志。工具轨迹显示创建使用 PowerShellTool，预览前的校验使用 BashTool。此前只在 mcp_exec_command 构造子进程环境时传递工作区，另两个工具由 openJiuwen 本机 ShellOperation 执行，校验进程取不到路径，回退到了控制台。

本地修复复用终端调用已有的环境作用域。三个本机入口共享同一条工作区解析规则，未绑定时移除继承的旧值。流式调用在交出每一块输出前恢复调用者上下文。沙箱不注入本机路径。原有工具权限和团队环境策略保持不变。

修改前 Windows 两个工具均复现继承旧值。修改后本机并发、未绑定、流式调用提前关闭及沙箱隔离用例通过。将命令目录切到 Skill 脚本目录，Windows 使用候选终端代码和 0.0.4 安装包的自带后端，WSL2 Ubuntu 使用源码版。两端各执行两次真实插件加载，每次均只在所绑定工作区的 `.logs/plugin-creator/` 创建一份校验日志目录。该证据不覆盖包含补修的新安装包。
