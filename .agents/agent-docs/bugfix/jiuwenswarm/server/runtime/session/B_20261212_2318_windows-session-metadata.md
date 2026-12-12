---
id: B_20261212_2318_windows-session-metadata
title: Windows 并发读取会话时元数据原子替换失败
type: B
author: EagleZhou
author_email: zhousai5@huawei.com
modules:
  - jiuwenswarm/server/runtime/session
files:
  - jiuwenswarm/server/runtime/session/session_metadata.py
  - jiuwenswarm/server/runtime/session/_windows_replace.py
  - jiuwenswarm/server/runtime/session/lifecycle.py
  - tests/unit_tests/server/test_session_metadata.py
designs: []
design_note: 沿用原有原子替换和会话隔离契约，修复发布验收中复现的 Windows 读写竞争。
---

# Windows 并发读取会话时元数据原子替换失败

## 现象与影响

Windows 上，持续读取约 200 KB 的 `metadata.json` 时，`test_write_is_atomic_no_empty_window` 五次运行均在写入端的 `os.replace` 抛出 WinError 5。显式指定用户会话目录的两轮并发测试还读到了 14 次空结果。空结果会影响会话信息展示，现场没有证据表明历史文件被删除。

## 根因与修复决策

普通读取句柄可能短暂阻止目标文件被替换。高频读取时，即使写入端重试也可能反复错过句柄释放的间隙。显式目录读取未与写入共享进程内文件锁，遇到短暂共享冲突会走异常处理并返回空字典。

- 保持同目录临时文件和 `os.replace` 主路径。在 Windows 首次遇到错误 5 或 32 时，尝试在读取间隙取得目标文件句柄，使用 `FileRenameInfoEx` 原子替换。对目标文件的共享冲突最多等待 0.5 秒，在退出时释放句柄。
- 系统或文件系统不支持该操作、无法获得权限时继续原有的有限重试，耗尽后抛出异常。整个过程不截断或预删旧文件。
- 普通读取和显式目录读取共用文件锁与短暂共享冲突重试。显式目录仍取调用方给出的路径，保持多用户隔离。

## 回归证据与适用范围

在 Windows 的 release-linggan 工作区复跑原用例五次，每次 60 次写入，均未观察到空文件、文件消失或内容残缺，最终消息数均为 59。另两轮使用显式用户目录，每轮 60 次写入、66 次读取，合计 132 次读取均有内容且会话 ID 正确。定向用例还覆盖非 ASCII 路径、短暂读取冲突和持续拒绝替换。

## 遗留

本轮使用独立 Python 进程验证。未逐一验证所有 Windows 文件系统和长期独占句柄场景。持续拒绝替换仍应报错，以免上层误以为写入成功。
