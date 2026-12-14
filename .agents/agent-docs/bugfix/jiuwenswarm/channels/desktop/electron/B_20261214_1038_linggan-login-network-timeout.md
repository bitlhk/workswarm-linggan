---
id: B_20261214_1038_linggan-login-network-timeout
title: 灵感登录成功后网络受限导致桌面端停留在网页
type: B
author: EagleZhou
author_email: zhousai5@huawei.com
modules: [jiuwenswarm/channels/desktop/electron, scripts]
files:
  - jiuwenswarm/channels/desktop/electron/linggan_login.cjs
  - jiuwenswarm/channels/desktop/electron/linggan_sso.cjs
  - jiuwenswarm/channels/desktop/electron/main.cjs
  - scripts/build-electron-exe.ps1
  - scripts/build-electron-exe.sh
  - tests/electron/linggan_login.integration.cjs
  - tests/electron/linggan_sso.test.cjs
  - tests/electron/startup_shutdown.test.cjs
  - tests/unit_tests/test_electron_windows_packaging.py
  - tests/unit_tests/scripts/test_macos_desktop_entry.py
designs: []
design_note: 依据用户确认的登录交互方案和 S_01_linggan-sso 修复现有启动流程。
---

# 灵感登录后的网络异常处理

## 现象与根因

网页完成登录后，桌面主进程还要向固定校验地址发起独立请求。旧流程每 1.5 秒轮询，一次请求最多等 8 秒。网络受限、返回异常状态或校验超时都会继续轮询，没有总时限和可操作的提示。网页已经进入灵感首页，桌面仍在等待校验。用户关闭窗口后，通用启动异常处理又会弹出错误。用户现场的具体网络限制尚未确定。

## 修复与契约

按 S_01_linggan-sso，侦听登录分区 Cookie 变更，按校验地址重读后切换到本地验证页。快速通过的缓存恢复保持静默。签发端返回 204 且同一凭据仍有效时才放行。网络异常的自动重试共用 15 秒，截止时中止请求并忽略迟到的结果。重新验证保留原凭据及缓存期限，重新登录清空凭据。401/403 要求重新登录。首次启动取消登录时正常退出，工作台内取消重新登录时保留工作台。日志只记录错误类别、允许的网络错误码和 HTTP 状态码。

## 回归证据与适用范围

在 Windows 使用 Electron 执行 `tests/electron/linggan_login.integration.cjs`，隔离内存分区和用户目录，使用合成 Cookie 和本机 HTTP 服务。持续不响应时约 15 秒显示失败页，网络恢复后用原凭据重试通过。缓存恢复持续返回 503 时可清除内存和保存的凭据并返回登录页。断开一次连接后自动重试成功。403 不放行，退出按钮和关闭窗口均取消启动。

Node 测试覆盖迟到的 204、错误响应、缓存过期和撤销、启动取消与脱敏。构建测试覆盖 Windows 和 macOS 的新模块复制与必需文件校验。中英文操作说明见 `docs/zh/desktop-sso.md` 和 `docs/en/desktop-sso.md`。未使用正式账号或修改系统网络，未验证具体企业代理环境、新安装包和 macOS 实机。
