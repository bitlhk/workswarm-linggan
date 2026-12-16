---
id: F_20261216_1421_windows-upgrade-processes
title: Windows 原位升级的进程确认与清理
type: F
author: EagleZhou
author_email: zhousai5@huawei.com
modules:
  - scripts
  - tests/unit_tests/common
  - tests/unit_tests
files:
  - scripts/installer-electron.iss
  - scripts/preserve-windows-cli.ps1
  - tests/unit_tests/common/test_windows_cli_paths.py
  - tests/unit_tests/test_windows_installer_progress.py
designs: []
design_note: 用户在对话中确认了检测、尝试正常关闭、显式确认强制关闭和复查的方案，未建独立设计。
---

# Windows 原位升级的进程确认与清理

## 决策和范围

2026-12-16 在 release-linggan 的 76a9b66ea 上扩展 [S_02_linggan-release](../specs/jiuwenswarm/common/S_02_linggan-release.md)。插件可以在启动器退出后继续用内置 Node 监听本地端口，原有 CLI 保护因此会在升级前拒绝备份。保留原有检查，在保全前提供处理已知进程的入口。仅 Windows Electron 安装器使用新入口。

只对已注册的当前安装目录和当前 Windows 会话内的已知相对路径执行操作。交互模式先请求带主窗口的桌面或后端进程退出。无窗口的独立运行时没有通用的正常退出协议，需要用户确认。每批最多显示八项。确认只授权该批路径、PID 和启动时间匹配的实例，持有进程句柄复核后关闭，再扫描新增实例。静默模式遇到占用停止，保留未确认进程。主程序互斥锁、旧管理员安装迁移和 CLI 原有校验保持生效。插件的日常进程回收仍由插件负责。

## 验证与边界

- Windows PowerShell 测试覆盖两代 Node 目录、路径和启动时间不符、同名外部进程以及确认关闭后复查。
- 用独立 AppId 及精简测试载荷编译 Inno Setup 6 安装样本，隔离用户数据并停用真实 PATH 写入。启动独立的 Node 监听进程后退出其父进程。静默安装返回 7，向导取消和重新检测均保留旧版。打开确认框后启动另一实例，向导再次单独确认。确认后安装返回 0，文件与卸载注册表版本均从 0.0.6 更新为 0.0.7，原目录自定义文件可在保全副本读回，旁路同名进程保持运行。
- 最小化测试窗口收到外部关闭请求，执行关闭回调和退出后的保存操作，退出码为 0，复查无残留。
- CLI 保全、安装器进度、Electron 打包和卸载保护四组测试合计 135 项通过。首次运行通过 126 项，9 项进度测试缺失正式安装器提供的 GetLegacyAdminUninstaller 实现。为独立向导提供无旧版管理员安装的测试替身后，原断言不变，重跑 9 项全部通过。
- 样本未包含完整生产后端和真实插件。未改动生产安装或重新发布版本。改变进程规则、打包布局或安装向导后应重新运行以上场景。
