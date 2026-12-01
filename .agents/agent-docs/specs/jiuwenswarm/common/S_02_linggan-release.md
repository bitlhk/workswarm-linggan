---
id: S_02_linggan-release
title: 灵感版发行身份与手动更新契约
type: S
author: EagleZhou
author_email: zhousai5@huawei.com
modules:
  - jiuwenswarm/common
  - scripts
  - .github/workflows
files:
  - scripts/build_config.py
  - scripts/linggan_release.py
  - jiuwenswarm/common/linggan_release.py
  - jiuwenswarm/common/updater.py
---

# 灵感版发行身份与手动更新契约

- 主线版本由 project.version 管理；灵感身份由 tool.jiuwenswarm.release 管理。RELEASE_VERSION 为主线号-linggan-灵感号，VERSION 仍是 Python 主线版本，合入主线不得重写灵感号。
- 无 edition 时保留原有主线产物命名和更新入口。灵感 edition 的更新入口是 browser：展示 GitCode 发行地址，允许查询元数据，禁止后台下载/自动安装。源码运行的灵感版也遵循此渠道。
- GitCode 发行仓为 hw_finance_cicd/WorkSwarm-linggan。客户端匿名或使用显式后端 GITCODE_RELEASE_READ_TOKEN 查询，不复用旧全局默认凭证。401/403/404 对应 browser_required；HTTP 400 且服务端明确 No latest release found 对应 no_release。两者清除旧最新版本缓存，不等于 up_to_date；不回退主线。
- 读取版本必须完整匹配三段主线号-linggan-三段灵感号，主线优先再比较灵感数字，不接受 prerelease/pre/draft。公开状态不含凭证。
- 更新面板通过 open_app_link 打开系统浏览器；网页使用新标签。浏览器 GitCode 登录不向 Swarm 后台提供授权。
- 正式包名包含独立发行版本和平台架构，内部程序名、bundle identifier 和数据路径不变；原生数字版本保持平台合法格式。
- GitHub 两端构建仅生成 Artifact。统一发布入口校验 tag/源码，要求 Windows 安装包、便携包、Mac arm64 DMG 来自相同 SHA，摘要和大小一致才上传 GitCode pre。目标 GitCode tag 必须已同步到该 SHA。没有自动推广 latest；同版本禁止覆盖。
- CI 发行凭证只从受保护环境取得，不能嵌入安装包或日志；上传对象存储仅使用 API 返回的上传请求头，不能转发 GitCode 私人 Token；私人 API 不跟随重定向。

- Windows CI 便携 ZIP 使用显式 SevenZipPath 创建，强制 UTF-8 文件名；用 .NET ZIP 目录确认必需程序和资源，覆盖中文及超长依赖路径。
