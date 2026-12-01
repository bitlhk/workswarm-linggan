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

真实发行列表以及无 type 参数的 latest API 匿名访问返回 HTTP 403（Unauthorized access）；latest?type=latest 返回 HTTP 400，消息为 No latest release found。当前环境没有专用读取 Token，未读取到真实最新版本，不能由这些响应证明仓库没有发布。客户端将该明确的无可见 latest 响应映射为 no_release，其余权限拒绝为 browser_required，清除旧的“最新版本”缓存，不把失败当作已是最新。发布账号未配置，未在 GitHub runner 上构建，也未向 GitCode 上传；不能把本地测试当作跨平台实际打包通过。当前 Windows 未签名、Mac ad-hoc 未公证方案仅为测试发行。
