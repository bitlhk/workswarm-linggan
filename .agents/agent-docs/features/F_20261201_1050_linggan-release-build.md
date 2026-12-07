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

## 2026-12-07 标签触发自动上传与云端凭证验证

用户要求保持默认分支，通过有工作流的发行源码完成构建后直接上传。
此前将 workflow_dispatch 的入口发现限制扩大为发布必须修改默认分支，结论撤销。
统一 release.yml 改为版本标签 push 时自动上传；手动 publish 输入继续保留。
Windows 已注册工作流新增 verify_gitcode 输入，从 release-linggan 分支运行轻量
Ubuntu job，使用 GitHub Secret 读取并原样写回当前版本已有 Release 元数据，复核
源码、状态与附件名/大小。该检查不上传安装包，不覆盖 0.0.2，不创建测试版本。
更新相应单元测试、当前契约与双语发布说明；本轮不修改已发布版本标签。

验证：发行脚本回归 44 项通过（7.85 秒）。提交 c8fcdd3fe 后直接从
release-linggan dispatch 已注册 Windows 工作流，run 47835420614 成功；
verify-gitcode job 在 Ubuntu 使用 GitHub Secret 完成 Release GET / 原样 PATCH /
GET 核对，安装包 build job 按预期跳过。GitCode 凭证可读写，未新建或重传安装包；
此结果不冒充新版本全链路上传测试。默认分支仍为 test/mcp-file-bridge。
自动上传的事件条件已改为 tag push 或显式 publish，下一次发行标签须包含此提交。

## 2026-12-07 灵感版 0.0.2 发布准备

用户明确要求将 release-linggan 同步到 GitHub，构建并发布灵感版 0.0.2。
以 origin/release-linggan 的 ee584cd5a 为基线建立独立工作区，保留主工作区
未提交的 Trace 扩展改动；本版不包含那些尚未进入发布分支的内容。
主线版本保持 0.2.9，仅更新 tool.jiuwenswarm.release.version 到 0.0.2 并
执行 build_config.py --sync。同步发行相关测试的当前版本预期，并新增双语版本说明。

Windows 本地 Python 验证：118 项通过、1 项跳过；另 1 项 macOS TLS 证书
fixture 用例依赖 /usr/bin/openssl，当前 Windows 无法执行。该限制不是打包
成功的证据，最终以两端 runner 的真实构建和包内验证为准。
Electron 登录缓存与 macOS 菜单测试 16 项通过。
GitHub 未配置 gitcode-release environment；本轮通过现有 Windows/macOS
workflow_dispatch 构建同一提交，下载产物后按既有 prepare/publish 契约校验及发布。
不得覆盖 0.0.1 或把单端成功视为双端完成。CI 结果及来源链接随最终发行说明保留。

本轮最终交付：构建提交 400a64d61461d7acf7139297497fd95e05eabce9，三仓同步
release-linggan 与 0.2.9-linggan-0.0.2 标签。Windows run 47824873165 和 macOS
run 47824879654 均成功；Artifact 分别为 16064225989、16064605556。
macOS 包内可信 CA、未知 CA 拒绝、主机名拒绝及冻结 Python / Shell 验证通过。
通过 prepare 验证两端版本、源码、大小、SHA-256 后上传 GitCode pre，未推广 latest。
三个包大小为 Windows EXE 621508628、便携 ZIP 765205201、ARM64 DMG 872459874
字节。远端附件大小全部核对通过；通过授权附件下载 API 回读 SHA256SUMS.txt
与 release-manifest.json，逐字节匹配本地校验结果。浏览器附件地址在无 Web 登录
上下文下返回 403，保留仓库权限控制；未把 API 授权读回冒充匿名可下载。
最终说明删除原已在 0.0.1 存在的审计入口，避免将旧功能误报为本版新增。
收尾提交仅记录验证及修订发行说明；构建标签继续固定在 400a64d61，不改写产物。

2026-12-02 补充：实机发现 updater.* 仍由独立网关的主线副本处理，已新增应用组合入口并完成真实注册 handler、WebSocket 及桌面验证，81 项测试通过。根因及重启证据见 B_20261202_0917_gateway-release-updater；此前应用更新器单测不代表消费链路已接通。本轮未提交或重新发布。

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


## 2026-12-01 GitCode 手动更新面板细化

本轮基于 a8a260418 的工作区差异，实现用户确认的设计第 11 节。当前版本使用结构化的 upstream_version 与 edition_version，按“0.2.9 · 灵感版 0.0.1”展示；后端旧契约缺字段时保留完整 release_version。最新版本只显示成功读取的结果，未知显示“请到 GitCode 查看”。系统浏览器入口提升为主按钮，重新检查为次按钮，网页端保留新标签行为；浏览器打开失败使用独立本地化提示，不把后台错误原文当作用户说明。

此前真实匿名 latest 请求为 HTTP 429，服务端消息含机器人账号；这不能归因于用户缺少仓库权限。因此面板将权限拒绝、无可见 latest、限流及网络故障统一为中性手动查看说明，保留准确的内部原因，并清除过期的最新版本/更新标记。没有引入浏览器 Cookie 读取、GitCode 密码表单或登录成功回传；登录后应在 GitCode 页面查看版本和下载安装包。

后端使用独立非阻塞检查锁防止并发外部请求。retry_at 由后端决定，前端展示倒计时，手动点击或页面重挂载不能绕过；429 解析 Retry-After 秒数与 HTTP 日期，否则失败按 60/300/900 秒退避。成功重置失败计数并冷却 10 秒。没有创建后台自动重试线程，后续请求通过已有检查入口并受冷却约束；进程重启后计数重置。本轮没有使用可见缓存，避免用户把历史查询当成最新状态。旧主线检查/安装逻辑继续使用原有路径。

验证环境为 Windows、Conda jiuwenswarm Python 3.11.16，Node/jsdom。Python 定向回归首轮 99 项通过，增加并发及网络故障用例后发行专用 34 项通过（两项新增，旧主线路径的 67 项结论仍适用），共 101 项。前端实际挂载 UpdatePanel 的 13 项测试通过，覆盖中英文身份/未知最新、原安装状态不阻断手动检查、真实最新响应展示、冷却、系统浏览器桥及打开失败，以及冷却在页面加载期间结束后按钮恢复；GitCode 网络返回以可控替身验证，未重复请求线上限流接口，也未验证真实桌面安装后的浏览器登录全链路。npm run build（TypeScript 与 Vite）通过；末次倒计时边界修复后，13 项前端测试及最终 npx vite build 再次通过（2m40s），Python 限流相关 8 项复验通过。构建有依赖注释、混合导入和大 chunk 提示，没有阻断错误。git diff --check 通过。本轮未重新打包、覆盖既有 0.2.9-linggan-0.0.1 发行附件或提交推送。


## 2026-12-01 设置页仍显示旧版本

现场 Conda jiuwenswarm 环境的 installed workswarm 元数据为 0.2.8，源码 VERSION 为 0.2.9，发行配置为 0.2.9-linggan-0.0.1。设置页由 config.get 的 app_version 渲染，AgentServer 控制面及两份旧配置 handler 仍取 get_runtime_version，因此会把旧 dist-info 当作本次应用版本。修复三处为 get_runtime_release_version：灵感版以组合发行号为准，上游无 edition 时仍取原 Python 版本，不改环境已安装元数据，也不人为提升本次发行号。

使用当前环境直接调用 config_service.get_panel，仅输出 app_version 验证为 0.2.9-linggan-0.0.1。当前 Electron 是 15:51:14 启动，AgentServer 是 15:52:40 启动，均早于本轮修改；已启动的后端不会因磁盘代码更新自动重载。此记录不声称当前旧进程已修复，应用需重启后才能重新读取。版本号仍为 0.0.1，不把尚未重新发布的本地变更冒充新发行。

新增 get_panel 回归显式模拟 installed=0.2.8，断言响应仍为组合发行号；与版本/构建日期定向测试共 13 项通过。额外运行 test_version.py 与 test_cua_config.py 共 49 项通过、1 项失败，失败为 test_frozen_backend_uses_external_resource_layout[darwin] 的 CUA 可用性探测（未执行本次修改的 app_version 读取），未扩大范围修复。git diff --check 通过，未重启、提交或打包。


## 2026-12-02 移除手动重新检查入口

用户要求去掉重新检查，并询问是否恢复仓库内更新器。当前共享网关已通过组合入口绑定 jiuwenswarm.common.updater.UpdaterService，故保留该实际使用的实现；直接回退会丢失灵感渠道行为。本轮只去掉灵感浏览器更新页的手动检查按钮、倒计时及未使用的双语文案，保留 GitCode 查看入口、后端退避以及主线非灵感页面原检查功能。此前关于次按钮与倒计时的界面决定由本轮需求替代；历史验证记录保留。

本轮验证：更新面板 12 项 Node 行为测试通过，覆盖未知/已知版本均没有手动检查按钮且保留 GitCode 入口；npm run build 通过，Vite 5m33s，TypeScript 无错误。通过 Ctrl+R 刷新真实桌面后进入更新页，无障碍树及截图确认只剩 GitCode 查看入口，版本与灵感更新来源仍正确。没有退出登录或重启后端。git diff --check 通过，未提交。
