---
id: F_20261201_1050_linggan-release-build
title: 灵感版独立身份、GitHub 构建与 GitCode 预发布
type: F
author: EagleZhou
author_email: zhousai5@huawei.com
designs:
  - D-20261201-0957-linggan-desktop-release
modules:
  - scripts
  - .github/workflows
  - jiuwenswarm/common
  - jiuwenswarm/channels/web/frontend/src/components/UpdatePanel
files:
  - pyproject.toml
  - scripts/build_config.py
  - scripts/linggan_release.py
  - scripts/build-electron-exe.ps1
  - scripts/build-electron-portable.ps1
  - tests/unit_tests/scripts/test_windows_portable_archive.py
  - .github/workflows/windows-build.yml
  - .github/workflows/macos-build.yml
  - .github/workflows/release.yml
  - jiuwenswarm/common/linggan_release.py
  - jiuwenswarm/common/version.py
  - jiuwenswarm/common/updater.py
  - jiuwenswarm/channels/web/frontend/src/components/UpdatePanel/index.tsx
---

# 灵感版独立身份、GitHub 构建与 GitCode 预发布

用户明确选择先完成独立版本和发布构建，用户下载先跳到 GitCode 浏览器登录，暂不实现代理、OAuth 或应用内自动下载。本轮接续 D-20261201-0957-linggan-desktop-release 的首期范围。

独立版本维护在 pyproject.toml 的 tool.jiuwenswarm.release；主线版本和 TUI 依赖保持不变。build_config.py 生成运行时发行身份及带架构的包名。Windows Electron package.json 记录 portableBaseName，便携脚本从该份已构建包元数据命名，避免用当前源码冒充旧包版本。Windows/Apple 数字原生版本继续使用主线合法版本，灵感版身份展示于后端配置版本和更新面板。

GitHub 两端工作流调用既有构建脚本。修复 Windows 的 LiteralPath 通配错误（改为统一 Python 收集器），清除 macOS 不存在的测试和旧触发条件。统一发布任务校验真实 tag、等待双方产物、逐包验证来源 SHA/大小/摘要，只创建 GitCode pre。发布需要 GitCode 已存在相同源码 tag，避免仓库版本与构建源码脱节。工作流/上传 API 使用显式 Secret，未配置凭证不执行上传；没有执行任何真实远程写入。

UpdaterService 的少量入口委托独立 linggan_release 模块；灵感构建使用 browser 模式，不依赖旧用户主线更新配置。无发行 edition 的上游逻辑保留。此阶段灵感构建在源码/网页端也使用手动渠道，避免 pip 模式误把用户带回公共主线包；未实现灵感版 pip 升级发行。读取仅使用专用 GITCODE_RELEASE_READ_TOKEN 或匿名请求，不沿用源码旧默认凭证，也不收集浏览器 Cookie。检查与下载 API 401/403/404 时只引导浏览器，不能声称最新。

外部链接复用宿主 open_app_link 以打开系统浏览器，不使用仅允许 SkillHub OAuth 的 open_external_url。网页模式沿用普通新标签链接。发行页限制 GitCode HTTPS 路径。版本比较明确解析两个三段数字号，防截断；限制稳定版，预发布不推荐给用户。

## 验证与限制

已执行合并范围 181 项 Python 回归通过，覆盖构建配置、旧主线路径、灵感版本、两端产物完整性、损坏或不同 SHA 拒绝、预发布上传模拟、权限失败和现有 Electron 契约；后续异常类型细分及旧版本缓存清除后再验专用 26 项通过。前端 9 项行为测试通过，包括系统浏览器桥、旧安装状态不干扰手动更新及无可见正式版提示。前端生产构建通过；期间发现手动更新模式使原安装错误联合类型无法自动收窄，已显式区分错误对象并完成最终构建。未执行真实桌面窗口视觉验收。uv lock --check 和构建配置同步检查通过，未修改 uv.lock。

真实发行列表以及无 type 参数的 latest API 匿名访问返回 HTTP 403（Unauthorized access）；latest?type=latest 返回 HTTP 400，消息为 No latest release found。当前环境没有专用读取 Token，未读取到真实最新版本，不能由这些响应证明仓库没有发布。客户端将该明确的无可见 latest 响应映射为 no_release，其余权限拒绝为 browser_required，清除旧的“最新版本”缓存，不把失败当作已是最新。本地验收阶段尚未在 GitHub runner 上构建，云端验证结果见下方记录；未向 GitCode 上传 Release。当前 Windows 未签名、Mac ad-hoc 未公证方案仅为测试发行。


## 2026-12-01 首次云端构建与归档修复

提交 c26d85d53 已同步到 origin 与 github 的 feat/npm-plugin-import。GitHub 默认分支有独立附件/Mac 实验，未覆盖或合并其变更；两端工作流在本次功能分支 push 触发。

- macOS run 46566003196 成功，完整 DMG 生成，SSO 测试和收集通过，Artifact 15449182963 上传成功，压缩后 798529361 字节。来源 c26d85d53，链接 https://github.com/bitlhk/workswarm-linggan/actions/runs/46566003196 。
- Windows run 46566003353 完成后端冻结、完整校验和安装包生成，但便携 ZIP 的系统 tar.exe 进程退出 -1073741819（0xC0000005）。并非前端或后端编译失败。该次未上传 Artifact，失败日志保留在 GitHub。
- 修复：CI 显式选择 runner 预装 7-Zip；原 SevenZipPath 参数扩展为同时支持 ZIP/7z。ZIP 强制 UTF-8 文件名，并用 .NET 读取目录校验必需文件，避开 tar ZIP 创建/读取。未提供 SevenZipPath 时仍保留既有 tar 创建能力。
- 新增真实 Windows 归档回归，使用官方 7-Zip 25.01 独立控制台程序（只解压到 .git 内临时工具目录，不安装系统软件），验证空格路径、中文文件名、超过 260 字符的嵌套依赖、ZIP CRC 和发行包名。本地初测发现默认 ZIP 文件名编码不兼容，强制 Unicode 后本测试及发行回归共 27 项通过。

Windows 修复后 run 46569144890 在 e7e2e7345 上成功：安装包生成、7-Zip 归档、.NET 必需文件检查、收集与摘要计算以及 Artifact 上传均通过。便携包 729.7 MiB；Artifact 15450407607 包含安装包和便携包，合计压缩后 1381512697 字节。链接 https://github.com/bitlhk/workswarm-linggan/actions/runs/46569144890 。修复提交使用 [skip ci] 避免重复触发 Mac，再显式 workflow_dispatch 重跑 Windows，已验证该分支工作流可通过 CLI 手动触发。

两端均已实际构建通过。Mac 包来自 c26d85d53；Windows 包来自仅修复 Windows 归档与记录的 e7e2e7345。它们是本轮分别验证的测试产物，不混合作为同一源码 tag 的正式发行；正式发布仍需统一 tag 工作流重新构建两端并核对相同 SHA。Mac 的 codesign 与 DMG 摘要验证通过，Gatekeeper 因 ad-hoc/未公证而拒绝属于测试签名限制；Windows 未签名。未执行安装后真实账号登录或完整桌面运行验收，没有创建或推广 GitCode Release。
