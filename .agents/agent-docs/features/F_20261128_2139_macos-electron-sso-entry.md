---
id: F_20261128_2139_macos-electron-sso-entry
title: macOS 原打包入口包含灵感 SSO
type: F
author: EagleZhou
author_email: zhousai5@huawei.com
designs: []
design_note: 用户要求 macOS 打包包含灵感 SSO 和当前仓库代码，并明确要求保留原命名、避免扩大修改范围。
modules:
  - scripts
  - jiuwenswarm/channels/desktop
files:
  - scripts/build-macos.sh
  - tests/unit_tests/scripts/test_macos_desktop_entry.py
  - docs/zh/desktop-sso.md
  - docs/en/desktop-sso.md
---

# macOS 原打包入口包含灵感 SSO

原 build-macos.sh 直接执行 pywebview 流程，而灵感登录位于现有 Electron 主进程。最终仅在原脚本解析项目根目录后增加默认委托：在 macOS 上执行已有 build-electron-exe.sh，传递原命令参数及签名、公证环境变量。该既有实现已复制并校验 linggan_sso.cjs，重新构建当前前端和冻结后端。

不修改产品名、包名、build_config.py、产物命名配置、npm 入口或既有 Electron 实现。不拆分或重命名旧脚本，原 pywebview 流程仍保留在同一文件中，通过 JIUWENSWARM_MACOS_LEGACY_PYWEBVIEW=1 显式选择。默认路径在非 macOS 提前失败。旧路径的既有资源验证和测试引用保持原样。

最小回归覆盖参数和签名环境传递、包含空格的项目目录、失败退出码、非 macOS 拒绝及显式旧流程选择；并核对既有 Electron 实现的 SSO 必要资源和前后端构建。最终定向回归 74 项通过，git diff --check 通过；使用 Git Bash 执行默认入口分流测试，以受控 uname 模拟平台，未执行真正的 macOS 构建。上一版较大范围的脚本迁移、文档名称调整和额外冻结检查已撤回，不作为最终实现。

当前是 Windows 环境，未实际生成或签名 macOS DMG。最终需在 macOS 运行 bash scripts/build-macos.sh。
