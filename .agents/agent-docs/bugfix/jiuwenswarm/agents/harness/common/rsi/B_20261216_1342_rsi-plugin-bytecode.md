---
id: B_20261216_1342_rsi-plugin-bytecode
title: RSI 加载 Python 工具后误判插件基线变更
type: B
author: EagleZhou
author_email: zhousai5@huawei.com
modules:
  - jiuwenswarm/agents/harness/common/rsi
files:
  - jiuwenswarm/agents/harness/common/rsi/plugin_mcp.py
  - tests/unit_tests/rsi/test_plugin_mcp.py
  - docs/zh/RSI.md
  - docs/en/RSI.md
designs: []
design_note: 在验证已安装插件评测时复现。延续既有任务副本完整性契约，无独立设计。
---

# RSI 加载 Python 工具后误判插件基线变更

## 现象

在 Windows 和 Python 3.13 上，使用金融报告起步版 frc-report 1.0.2 创建 Harness 任务。模型能完成开题，源插件哈希不变，但评测后基线已变化。独立重现时发现新增 tools/__pycache__/annual_report.cpython-313.pyc 与 frc_tools.cpython-313.pyc。以 resume=True 校验任务材料抛出 RsiResumeInputChanged。

## 根因与修复

锁定的 core 在 resolve_plugin_parts 同步构造工具与 Rail 时用 importlib 执行包内文件，默认会在源文件旁写入字节码。保留原有完整目录哈希检查，避免遗漏真实改动。在上述同步调用外使用可重入锁和 try/finally 临时禁止字节码写入，异步绑定前恢复原值。单纯的提示词或技能插件仍沿用原生加载。含工具或 Rail 且不带 MCP 的包通过已有 DeepAgent._apply_extension_parts 登记加载记录。

sys.dont_write_bytecode 为进程级设置，极短的同步构造期间其他线程导入也可能跳过缓存写入。该约束只覆盖同步构造，工具运行时主动写文件或延迟导入的行为需要另外处理。此修复不修改历史任务副本。升级 core 时需复验同步解析和加载记录接口。

## 验证与防错

当前契约见 specs/jiuwenswarm/agents/harness/common/rsi/S_02_plugin-optimization.md。新增工具实际调用、模块加载异常、解释器状态恢复与代码变更负向对照。定向 pytest 覆盖 RSI、AgentServer 安装与运行、扩展包管理和 UAG，580 项通过，1 项因 Windows 符号链接条件跳过。

真实插件复测确认 19 个本地工具可用。隔离 Node 26 引擎通过场景查询、启动、首题领取、状态查询和模拟素材提交，从 retrieve 进入 derive。运行过程有 progress.jsonl，未跑完的运行用实时 status 验证。三个合成用例的真实模型运行后，原包与任务基线哈希均保持不变，恢复前材料校验通过。未执行完整七章报告或实际断点重启。模型分数不能替代工具轨迹检查，实测中有一次年报查询尝试未被初始评分条件发现，复测用禁止行为单独约束并拦截外查。
