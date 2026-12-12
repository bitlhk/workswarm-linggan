---
id: B_20261213_0006_linggan-desktop-packaging
title: 灵感版 Windows 长路径与 macOS 内置 Python 打包失败
type: B
author: EagleZhou
author_email: zhousai5@huawei.com
modules:
  - scripts
  - .github/workflows
files:
  - .github/workflows/windows-build.yml
  - scripts/jiuwenswarm_exe_entry.py
  - tests/unit_tests/scripts/test_inno_setup_compiler.py
  - tests/unit_tests/test_exe_module_dispatch.py
  - tests/unit_tests/test_windows_uninstall_guard.py
  - tests/unit_tests/scripts/test_linggan_release.py
  - pyproject.toml
  - jiuwenswarm/common/_build_config.py
designs: []
design_note: 恢复打包后已有的 Python 执行契约，并在 Windows 发布环境选择支持长路径的编译器。
---

# 灵感版 Windows 长路径与 macOS 内置 Python 打包失败

## 现象和影响

[首次构建](https://github.com/bitlhk/workswarm-linggan/actions/runs/48993102971) 使用 0.2.10-linggan-0.0.2 的提交 34890e293。Windows 组装完成后，系统插件开发示例的两个文件路径长达 265 和 266 个字符，超过 Inno Setup 6 的 260 字符检查。macOS 通过 TLS 和普通 shell 检查，但内置 Python 执行 `-c` 后退出码为零且无输出。两端构建均未通过，汇总和上传任务跳过。

## 根因与修复

- 构建机已有 Inno Setup 6，共用脚本不会自动安装新版。Windows 发布工作流在打包前确认使用 7 或更高版本。发现旧版或未安装时调用仓库已有的校验安装函数并再次检查。仅缩短构建目录仍可能让用户的安装目录触及限制。保留本地编译器选择和原有路径检查。
- 升级后打包入口丢失了 Python 命令和标准输入分发，还可能把后续参数里的脚本路径当作入口。参考本仓 5b08badb0 恢复入口解析、调用方工作目录、参数透传及捆绑标准库路径。保留原有 Core POSIX 助手的路径检查。卸载清理模式仍跳过工作区初始化。
- 失败标签保留，使用 0.2.10-linggan-0.0.3 重新构建。主线版本保持 0.2.10。

## 回归证据

修复前在 Windows 复现命令和标准输入两项缺少输出文件的失败。修复后针对入口、编译器选择、安装和卸载、版本及打包流程的 7 个测试文件共 137 项通过，7 项跳过。编译器选择覆盖已安装新版、仅旧版、未安装及安装后仍不符合要求。macOS 真实执行及 Windows 安装包生成仍由双平台发布工作流验证。
