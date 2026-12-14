# 灵感版桌面发布

灵感版号在根目录 pyproject.toml 的 `[tool.jiuwenswarm.release]` 中维护。构建时与 `[project].version` 组合为发行版本，例如 `0.2.9-linggan-0.0.1`。Python 包和 TUI 依赖沿用主线版本。

窗口和快捷方式显示「WorkSwarm 灵感版」。Windows 默认安装到 `%LOCALAPPDATA%\Programs\WorkSwarm-Linggan`，启动程序为 `WorkSwarm-Linggan.exe`。安装器不沿用上次选择的路径，如需自定义请在安装时选择。macOS 应用包为 `WorkSwarm-Linggan.app`。

首次从中文路径的版本切换时，请先退出旧客户端。新版本使用独立的 Electron 资料目录，需要重新登录。旧安装文件和登录缓存不会自动迁移。模型配置、插件和会话继续使用 `~/.jiuwenswarm-linggan` 或 `JIUWENSWARM_DATA_DIR` 指定的目录。

GitHub 只构建 Windows x64 安装包、便携包和 macOS arm64 DMG。发行仓是 https://gitcode.com/hw_finance_cicd/WorkSwarm-linggan 。当前工作流生成未签名 Windows 包及 ad-hoc 签名、未公证的 Mac 包，因此只上传 GitCode 预发布版；正式发行前须实机验收并确定签名方案。

## 首次配置

1. 将工作流和源码同步到 GitHub 构建仓的 `release-linggan` 分支，并同步到 GitCode 发行仓。标签推送使用该版本中的工作流，不要求修改 GitHub 默认分支。
2. GitHub 创建 `gitcode-release` Environment，配置发布凭证 `GITCODE_RELEASE_TOKEN`，限制可用分支/tag，并配置所需的人工审批。使用专用 GitCode 发布账号，只授权目标发行仓。GitHub GITHUB_TOKEN 不能用于 GitCode。
3. 修改灵感版号后提交，在这个提交创建完整版本 tag，例如 `0.2.9-linggan-0.0.1`，同步到两个仓库。GitCode 必须已经能够解析该 tag 为相同 SHA；发布脚本拒绝不一致的源码。

## 构建和发布

- 先把同一源码 tag 同步到 GitCode 发行仓，再推送 GitHub，自动执行两端构建、完整性校验及 GitCode 预发布上传。版本提交不要包含 `[skip ci]` 等跳过指令。
- 统一工作流也保留手动 `publish` 输入；尚未注册的工作流不应以修改默认分支作为发布前置条件，直接使用版本 tag 的 push 入口。
- 两端产物必须来自同一 SHA 和版本。统一脚本核对三份包的大小、SHA-256，生成 release-manifest.json 和 SHA256SUMS.txt。
- 发布 job 取得附件上传地址，以 PUT 上传 GitCode。发布保持 `pre`，验证附件注册和大小后结束，不自动改为 latest。
- 验收包后，在 GitCode 将预发布版设为正式最新版本。失败或缺包的版本不得推广；已存在的版本不覆盖，修复需要新版本号。

本地预检（仓库 Python 环境）：

```text
python scripts/build_config.py --sync --emit-json
python scripts/linggan_release.py validate-tag --tag 0.2.9-linggan-0.0.1 --ref-type tag
python scripts/linggan_release.py probe
```

probe 读取真实 GitCode latest API，不会发布。默认匿名；如管理员需要验证私有仓读取，在后端进程环境中注入专用 `GITCODE_RELEASE_READ_TOKEN`，不要写入源码、安装包或前端。它不使用旧全局默认 Token，也不接收浏览器 Cookie。403 只能说明请求被拒绝，需凭有效凭证进一步确认原因。

仅验证 GitHub 发布凭证时，可从已有注册的 Windows 工作流按分支执行：

```bash
gh workflow run windows-build.yml --repo bitlhk/workswarm-linggan --ref release-linggan -f verify_gitcode=true
```

该模式在 Ubuntu runner 中运行 `probe-publish`，跳过安装包构建。它读取当前版本的已有 Release、原样写回标题/说明/发行状态并复核，验证 Secret 的 API 读写能力；不创建版本、不上传或替换附件，也不提升 latest。仓库级 Secret 或同名 `gitcode-release` 环境 Secret 均由 GitHub 注入，日志不输出凭证。

## 用户更新

应用管理的网关使用 `jiuwenswarm.server.gateway_entry` 启动，以保证更新接口采用灵感渠道；直接启动依赖的 `agent_gateway.app_gateway` 不包含此应用装配。

更新面板显示主线号和独立灵感版号。点击“登录 GitCode 查看最新包”在系统浏览器打开发行页，用户登录 GitCode 并具备仓库权限后手动下载、安装。应用不收集 GitCode 浏览器登录凭证，不执行后台自动下载和安装。

若私有 API 返回 401/403/404，界面引导前往 GitCode，不声称“已是最新”，也不回退主线；有读取权限时才显示实际最新版本。灵感登录不自动授予 GitCode 仓库权限。

## 合入主线

主线升级只更新 `[project].version`，保留灵感配置，再执行构建同步；安装包名自动组合新主线号和现有灵感号。无需修改工作流中的版本常量。若以后启用 Mac Intel，需同时扩展平台工作流与精确产物集合，不能只往已有发行包目录塞入任意 dmg。

自动读取失败（包括访问拒绝、限流、网络故障和没有可见 latest）时，最新版本显示“请到 GitCode 查看”，并提供中性的登录查看提示。429 表示限流，不能判断为用户无权限。页面仅保留“登录 GitCode 查看最新包”入口，不提供“重新检查”或倒计时；后端查询仍遵守 Retry-After 和退避限制。浏览器登录不会自动授权 Swarm；在 GitCode 页面查看并下载后手动安装。

Windows 发布工作流要求 Inno Setup 7 或更新版本，以支持构建和安装时的长路径。如果构建机只有旧版本或找不到编译器，工作流会下载仓库固定的版本，核验 SHA-256 后安装，再次确认编译器版本。便携 ZIP 仍由构建机预装的 7-Zip 使用 UTF-8 文件名创建。

macOS 打包会通过内置 Python 验证 Skill 的命令、标准输入、模块和脚本执行。验证包含调用方工作目录、参数传递、相邻模块导入及内置标准库访问。任一检查失败时停止发布。

个人版请在侧栏打开「更新」核对主线版本和灵感版号。例如，主线 0.2.10 与灵感版 0.0.2 对应发行标签 `0.2.10-linggan-0.0.2`。源码修改不会自动提升发行号，后端版本代码改动后需重启应用。

## 发布前桌面复核

- 在集群模式分别验证正常完成、会话预算耗尽和单次工作流预算耗尽。主对话应显示停止原因。重新打开历史会话后，提示仍在且不会重复。正常完成的工作流保留最终回答。
- 在「我的扩展」中导入固定版本，区分找不到包或版本、下载失败、本地 ID 冲突和内置 ID 冲突。移除或更换 ZIP、编辑 npm 包名或版本后，应清除上次导入的错误。
