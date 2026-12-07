---
id: B_20261207_0928_frozen-python-stdlib-path
title: 修复冻结 Python 入口覆盖标准库搜索路径
type: B
author: EagleZhou
author_email: zhousai5@huawei.com
modules:
  - scripts
files:
  - scripts/jiuwenswarm_exe_entry.py
  - scripts/verify_frozen_shell.py
  - tests/unit_tests/test_exe_module_dispatch.py
  - docs/zh/desktop-macos-tls-edit-fix.md
designs: []
design_note: "按 PR #7 的未完成评审意见修复冻结入口，不新增独立设计或改变已支持的启动模式。"
---

# 冻结 Python 入口覆盖标准库搜索路径修复记录

## 现象与影响

基线为 PR #7 合并提交 `7f23d12804b9f544f5994cd74b59252b8359093f`。
冻结 Python 在脚本、模块、内联和 stdin 的非隔离调用中可能无法导入尚未加载的标准库。
最小 PyInstaller 冻结运行时加载合并版入口后，`-c "import heapq"` 报
`ModuleNotFoundError: No module named 'heapq'`，退出码为 1；源码环境的既有测试通过。
参数误分发和脚本同目录导入的早期评审场景已解决，不属于本次重新打开的问题。

## 关联设计与当前契约

没有独立 D。本次恢复冻结 Python 启动入口应保留内置运行时导入能力的约束。
现有支持范围及构建入口见 `docs/zh/desktop-macos-tls-edit-fix.md`、
`scripts/build-macos.sh` 和 `scripts/build-electron-exe.sh`。
相关根因与既有 Memory 动态模块漏包不同，后者记录继续有效，不在本次改动中替代。

## 根因与修复决策

`_frozen_python_path()` 原先直接覆盖 `sys.path[0]`。普通解释器的首项通常是入口目录，
但 PyInstaller 冻结进程的首项是 `base_library.zip`。覆盖后归档退出搜索路径，
已缓存模块掩盖了问题，尚未加载的归档模块则导入失败。

- 非隔离调用使用 `sys.path.insert(0, path0)`，完整保留原有冻结运行时路径。
- `-I` / `-P` 调用继续不添加入口目录；正常完成和异常退出均恢复原搜索路径及参数。
- 单元回归从首项 `base_library.zip` 中实际导入唯一测试模块，覆盖四种启动模式、
  正常/异常退出及隔离调用；避免只断言实现中的赋值语句或依赖预加载的标准库。
- 在既有冻结 Shell 门禁中新增独立 Python 子进程，检查其确为冻结入口、
  `base_library.zip` 仍在搜索路径中，并执行 `heapq.nsmallest`。
  非零退出或输出不符使构建失败，通过后增加 `frozen_python_stdlib` 回执。

未选择预加载 `heapq` 或单独收集该模块：这只能掩盖个别模块缺失，不能恢复丢失的搜索路径。
未通过增加工作目录处理隔离调用，避免改变内部 Shell helper 的既有隔离行为。

## 回归证据与适用范围

2026-12-07，Linux / Python 3.12.3；候选为本记录 files 中的工作区差异。

- 修复前运行新增 ZIP 导入回归：8 个非隔离用例因模块不可导入而失败，2 个隔离用例通过。
- 修复后定向 pytest：`test_exe_module_dispatch.py`、`test_exe_startup_error_reporting.py`、
  `test_desktop_tls.py`、`test_desktop_electron_contract.py`，78 passed、4 subtests passed。
  使用仓库虚拟环境及已有 pytest 依赖缓存，禁用默认覆盖率输出；不是全量依赖重建。
- 复用锁定 PyInstaller 6.20.0 的最小 Linux 冻结容器，以数据文件加载当前未经改写的入口源码，
  仅提供构建标识常量，不启动完整桌面服务。脚本、模块、内联、stdin、`-I`、`-P`
  六种调用的 `heapq.nsmallest` 均返回预期结果，退出码均为 0。
- 将新增门禁代码原样送入该冻结子进程：修复前因 `bundled stdlib path missing` 失败，
  修复后返回 `WS_PYTHON_STDLIB_OK [1, 2]`，退出码为 0。
- 未执行格式化或静态检查，未重建完整 macOS DMG 或验收 Mac GUI。

## 防错模式与资料同步

冻结运行时的搜索路径不能按普通解释器的入口目录位置解释；添加调用目录时保留运行时路径。
回归同时检查真实归档导入和独立冻结子进程，避免模块缓存或源码环境掩盖打包故障。
当前约束已同步到桌面修复说明，故障记录及索引由 `sync_documents.py` 维护。

## 遗留与后续

完整 macOS 后端/DMG 需在 Mac 构建环境重新执行既有 Shell、TLS 和安装包门禁，
并检查新的 `frozen_python_stdlib` 回执。Linux 最小冻结容器不替代 macOS 系统 TLS、
GUI 快捷键或完整发行包验收；旧安装包不会因源码修复自动更新。
