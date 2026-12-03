---
id: D-20261201-0957-linggan-desktop-release
title: 灵感版桌面构建发布与独立更新设计
slug: linggan-desktop-release
status: approved
stage: active
author: EagleZhou
author_email: zhousai5@huawei.com
reviewers: []
approved-date: 2026-12-01
created: 2026-12-01
updated: 2026-12-01
domain: tooling
modules:
  - .github/workflows
  - scripts
  - jiuwenswarm/common
  - jiuwenswarm/channels/desktop
  - jiuwenswarm/channels/web/frontend/src/components/UpdatePanel
tags: [linggan, desktop, release, github-actions]
scope: 两个平台构建工作流、灵感版版本身份、GitCode 私有 Release 和桌面更新入口
related: []
type: D
files: []
---

# 灵感版桌面构建发布与独立更新设计

## 1. 背景与设计边界

用户要求侧边栏更新改为本团队 GitCode 私有 Release，GitHub 仅承担打包，安装包体现 WorkSwarm-0.2.9-linggan-0.0.1，当前版本同时显示灵感版号。本文是待确认方案，不表示工作流已运行或已经发布。

本次独立新增发行渠道设计；保留已有 macOS Electron SSO 决策及调用入口。当前本地 `.github/workflows/windows-build.yml`、`macos-build.yml` 是未跟踪输入文件，不在设计阶段改写。Git remote github 指向 https://github.com/bitlhk/workswarm-linggan，仅作为构建仓。发行仓由用户明确指定为 https://gitcode.com/hw_finance_cicd/WorkSwarm-linggan，有访问控制；当前未获得用于验证该私有仓的凭证，未验证其实际 API、成员权限及附件下载行为。Actions 配额及证书尚未核实。

## 2. 已核实的工作流问题

| 位置 | 当前问题 | 设计处理 |
|---|---|---|
| windows-build.yml / Collect packages and checksums | Get-FileHash -LiteralPath 的参数是 windows-artifacts/*，LiteralPath 不展开通配符，无法生成预期校验和 | 先 Get-ChildItem -LiteralPath 枚举文件，再逐个以 FullName 计算；打包收集阶段失败必须中止 |
| macos-build.yml / on.push | 限定旧分支 test/mcp-file-bridge 且 paths 指向不存在的 macos-test.yml，而当前文件叫 macos-build.yml | 普通验证使用手动触发；正式发布由统一版本 tag 调度 |
| macos-build.yml / TLS、menu、attachment 步骤 | scripts/verify_desktop_tls_bundle.py、scripts/verify_attachment_bundle.py、tests/unit_tests/test_desktop_tls.py、tests/electron/macos_edit_menu.test.cjs 均不存在 | 删除跨分支遗留引用，使用当前仓库真实验证入口；若确实需要该功能，先另行引入实现，不创建假通过检查 |
| 两个工作流 | 只有 upload-artifact，七天保存，不创建 GitHub Release，contents 权限只有 read | 测试构建继续使用 Artifact；独立发布任务使用 GitCode CI 发布凭证上传到私有发行仓；GitHub 的 contents: write 不能授予 GitCode 权限 |
| macOS 包收集 | 通配收集所有 dmg，并追加架构与提交号，未严格核对预期产物 | 依照统一构建配置精确收集；提交号放构建元数据，正式文件名保持稳定规则 |
| 平台工具链 | Windows 固定 Node 22.13.0，macOS 使用浮动 Node 22；Windows 没有显式安装 Bun | 统一固定经过验证的 Node、uv、Bun；确认 Windows 脚本的 Bun 引导是否可用，再决定显式预装，不把它先认定为构建失败 |
| 签名 | Windows -NoSign；macOS ad-hoc 签名且不公证 | 这些只能作为测试产物；正式发布前确认 Windows 签名和 Apple Developer ID/公证配置，未签名发行必须明确标注，不能声称可无提示安装 |

macOS 当前脚本已根据本机架构检查 Electron、Node 和后端，接受 arm64/x86_64；不能沿用旧文档中“只支持 ARM”的结论。建议首期发布 Windows x64 与 macOS arm64，Intel 作为可选测试目标，等端到端验证后启用正式发行。仅提供 runner 选项不等于 Intel 产物已验收。

## 3. 版本与命名

不把 0.2.9-linggan-0.0.1 直接写进 Python project.version。它是产品发行名称，不符合现有 Python 版本语义，也可能破坏锁文件、TUI 依赖和安装器数字版本字段。

保留 pyproject.toml 的主线版本 0.2.9。建议新增 [tool.jiuwenswarm.release]，包含 edition=linggan、version=0.0.1、provider=gitcode、repo_owner=hw_finance_cicd、repo_name=WorkSwarm-linggan。build_config.py 统一派生并生成运行时常量和构建元数据；不依靠仅有 CI 环境变量，否则本地构建与 CI 可能不一致。

| 用途 | 首版值 |
|---|---|
| 主线/Python 包版本 | 0.2.9 |
| 灵感版版本 | 0.0.1 |
| 发行身份、Release tag | 0.2.9-linggan-0.0.1 |
| Release 名称 | WorkSwarm-0.2.9-linggan-0.0.1 |
| 界面版本 | 0.2.9 · 灵感版 0.0.1 |
| Windows 安装包 | WorkSwarm-0.2.9-linggan-0.0.1-windows-x64.exe |
| Windows 便携包 | WorkSwarm-0.2.9-linggan-0.0.1-windows-x64-portable.zip |
| macOS 安装包 | WorkSwarm-0.2.9-linggan-0.0.1-macos-arm64.dmg |
| 未来 Intel 安装包 | WorkSwarm-0.2.9-linggan-0.0.1-macos-x64.dmg |

保留 workswarm.exe、WorkSwarm.app、现有 bundle identifier 和用户数据目录，避免破坏安装替换和旧数据识别。版本和渠道从构建层生成，UI 不自行拼接；冻结运行时优先使用已嵌入发行元数据，不允许 importlib.metadata 的 0.2.9 覆盖发行身份。Windows 数字 FileVersion、ProductVersion 及 macOS CFBundleVersion 要独立映射为各平台合法格式；优先沿用主线数字版本并另存灵感版本元数据，验收安装器是否允许同主线升级和正常覆盖，若比较器依赖数字版本则使用统一递增的构建序号，不写入复合字符串。TUI 依赖继续使用主线版本，不要求为每次灵感版发布同名 TUI 包。

不采用只重命名 dist 文件的方案：这无法修复应用里的当前版本及更新识别。

## 4. 发布流程

```mermaid
flowchart LR
  T[灵感版版本 tag] --> W[Windows 构建与验证]
  T --> M[macOS 构建与验证]
  W --> R[收集同一提交的全部安装包]
  M --> R
  R --> D[上传 GitCode 私有候选 Release 与清单]
  D --> P[验收后标记可更新]
  P --> A[服务端检查用户更新权限]
  A --> U[灵感版桌面检查与下载]
```

保留两份平台工作流作为可复用构建任务，增加 release.yml 负责版本 tag 校验、等待两个平台成功、收集同一 SHA 的安装包、生成清单，以及调用 GitCode 发布 API。GitHub 只保存构建所需源码和临时 Artifact，不建立面向用户的 GitHub Release。GitCode 发行 tag 必须落在与构建源码一致的提交，明确两仓 tag/commit 同步过程，不能在 GitCode 用同名 tag 指向不同内容。平台失败不进入发布；同名正式版不得覆盖重打。

GitCode 发布 job 单独使用 GITCODE_RELEASE_TOKEN，放受保护的 GitHub Environment Secret，仅受信任分支/tag 和人工放行的发布任务可用；普通测试与 PR 不获得该凭证。使用专用发布账号并按 GitCode 实际支持的权限配置最小权限、定期轮换。若 GitCode 凭证不能限制到单仓，专用账号也只授予这个发行仓权限。读取 Release、申请附件上传地址、上传字节和确认附件完整需要分别处理；不能使用普通仓库文件上传接口代替大安装包附件接口。不得把上传预签名 URL、凭证或包含凭证的请求 URL 写入日志。

GitCode 草稿/候选发布状态和 GitHub 不能假定同构，实施前对目标仓 API 实测。如有可用草稿功能则使用；否则采用受控候选版本加独立稳定发布指针，验收且文件完整后才允许更新服务返回这个版本。不能仅凭最后创建/更新时间把候选包推送给用户。

Release 包含安装包、便携包、SHA256SUMS.txt、release-manifest.json。清单包含 schema_version、edition、upstream_version、edition_version、release_id、source_commit、平台架构及附件 SHA-256；构建时间和工具版本另行记录。SHA256 不代替发行签名。

## 5. 私有发行鉴权与独立更新渠道

发行来源唯一指向 https://gitcode.com/hw_finance_cicd/WorkSwarm-linggan 。服务端或直接连接模式使用 GitCode Release API；客户端不能因为连接失败退回主线 GitCode，也不能继续使用旧 updater.py 中硬编码默认凭证。配置 provider=gitcode 表示实际发行存储，更新访问模式单独区分 proxy/user-token，不能把代理虚构成普通 GitCode 域名。

### 5.1 推荐：服务端代理，复用灵感登录

桌面使用已有灵感登录会话向团队后端或 UAG 的更新接口发起检查/下载；这是建议新增能力，当前未确认已有对应接口。服务端验证登录凭证的签发者、受众、有效期及相应用户权限，然后使用服务端保管的只读 GitCode 凭证查询 Release。客户端只收到经过筛选的元数据和下载入口，不得到 GitCode 团队 Token。

权限必须选择清楚：若希望严格保持 GitCode 原仓库成员边界，则需要可信的灵感用户与 GitCode 用户绑定、成员权限核验和撤权传播；单个共享读账号无法替客户端证明其拥有 GitCode 权限。若用户确认将分发授权改为团队业务规则，则使用明确的工作台/用户组/白名单权限，并记录这相当于新增分发授权边界，不以“登录成功”代替授权。不能擅自认为所有灵感用户都可下载。

检查和下载都鉴权。优先让服务端缓存经过确认的安装包并通过受控接口流式下载，支持大文件、Range、断点续传及限流；如使用短时下载票据，应绑定版本、附件和授权用户，并有明确有效期。原始 GitCode/OBS 附件链接的可公开性、重定向及失效行为需实际验证，不能假定私有仓里附件一定私有，也不能把可能长期有效的原始下载 URL 当作访问控制。已被授权用户下载到本地的安装包无法通过后续撤权收回。

服务端使用独立 GITCODE_RELEASE_READ_TOKEN，既不与 CI 发布凭证共用，也不通过客户端 UI、状态事件、下载日志或错误文本返回。跨域跳转不得转发私人 Token；仅受信任的固定上游可收到 GitCode 头。后端刷新登录凭证沿用已有 SSO 生命周期，401 提示重新登录，403 提示无更新权限，网络故障提示重试；404 不直接推断为不存在，因为私有资源可能隐藏其存在性。

### 5.2 备选：每位用户绑定自己的 GitCode 凭证

若暂时没有更新服务，且所有用户本来就是发行仓成员，可以先使用各自 GitCode PAT。元数据与附件下载都必须带对应凭证，优先 Header，存操作系统凭证库，退出/撤销时清理；不放普通 YAML、前端存储、完整 URL 或安装包。GitCode OAuth 作为后续改善体验方案，需要注册应用并验证该实例授权流程，不在本方案中声称现有 SSO 可直接换取 GitCode 凭证。

优点是沿用 GitCode 原成员权限且无需共享服务账号代理；代价是用户需要额外配置，Token 到期和轮换需要处理。用户在外部浏览器登录 GitCode并不意味着后台 Python 下载请求已经有同一会话。

### 5.3 版本、下载与 UI 契约

当前 VersionSource._clean_version 会截断复合版本；桌面比较还依赖当前 tag 发布时间。灵感发行保留完整 release_id，核对 tag/清单，并分别比较主线版本和灵感版本，主线优先、同主线再比较灵感版号，默认禁止降级。0.0.10 高于 0.0.9；当前 tag 缺失不阻断比较。主线普通发行保留既有算法。

安装包按 OS/进程架构匹配清单，校验 schema、edition、版本及 SHA-256；同 OS 多包不使用模糊文件名选择。缺包明确显示暂未提供。便携包不交给安装器自动安装。pip 仍沿用原有 PyPI 行为，本次不宣称支持灵感版 pip 独立发行。

旧配置可能持有主线默认地址，灵感元数据提供渠道权威并迁移旧默认；不能只改 resources/config.yaml。UpdateStatus 增加完整发行身份、展示版本及发行页面字段，兼容旧消费者。后端及 UI 不混用机器版本和展示字符串。

目标面板：当前版本“0.2.9 · 灵感版 0.0.1”；更新来源“灵感版发行（GitCode）”；最新版本“0.2.9 · 灵感版 0.0.2”。未登录显示“登录后检查更新”，无权限显示“当前账号暂无更新权限”；检查/下载/安装进度沿用现有样式，中英文同步。发行说明如需鉴权应在应用内通过同一代理读取，不能默认外部网页已登录。

## 6. 旧版本迁移

旧包当前仍指向主线，无法靠发布我们自己的 Release 自动切换。首个灵感独立发行版需要用户从团队地址手动下载安装一次，或单独提供明确授权的配置迁移；不能指望旧客户端自动发现。新包启动时保留账号凭证、会话、插件和用户目录，只迁移匹配旧主线默认值的更新配置。版本元数据缺失时 UI 显示主线版本及“灵感版本未知”，不伪造 0.0.1，不自动发起不确定的更新。

## 7. 实施与验收计划

1. 修复两份 yml 真实阻断点，并完成 GitHub 上各平台实际构建；本地代码阅读不能替代 runner 验证。
2. 构建版本配置、运行时元数据、安装包命名统一；跨平台文件版本字段使用合法格式。
3. 增加灵感渠道、完整版本解析、精确架构匹配和摘要验证，保留公共主线和 pip 行为。
4. 更新面板接入显示字段，中英文同步；用真实桌面包验证从 0.0.1 升到 0.0.2 后身份、登录和数据仍正确。
5. 增加 GitCode 候选发布与验收后启用更新步骤，确认所选权限方案后再接入用户分发。

验收覆盖：tag/源码不一致中止；同主线灵感补丁升级及数值位数；主线提升；相同版不更新；新发布时间的旧版不降级；草稿/预发布排除；当前 tag 缺失；网络失败保留已安装版本且不退回主线；旧默认配置迁移；两个 Mac 架构精确选择；缺包/错误 edition/损坏清单/摘要错误拒绝；任一平台构建失败不发布；便携版不误自动安装；旧账号和数据保留。签名、公证及企业网络实际下载必须实机验证。

## 8. 待确认项与参考

已确认 GitHub 仅构建，发行仓为 GitCode hw_finance_cicd/WorkSwarm-linggan，存在权限控制。推荐服务端代理，但新增服务位置、按原 GitCode 成员或业务用户组授权尚待确认；如所有用户本来都是仓库成员可先选个人 Token 方案。目标仓 API、下载重定向/访问控制、候选发布状态、签名证书及 Intel 发行待实测。本次仅修订方案，未修改代码、执行 CI 或发布。

依据：当前两份 yml、scripts/build_config.py、common/version.py、common/version_source.py、common/updater.py、Electron macOS/Windows 构建脚本。设计与旧 SSO 打包记录是互补关系，未废弃既有 SSO 契约。

外部参考：
- https://learn.microsoft.com/en-us/powershell/module/Microsoft.PowerShell.Utility/Get-FileHash
- https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax
- https://docs.github.com/en/rest/releases/releases
- https://packaging.python.org/en/latest/specifications/version-specifiers/


## 9. 2026-12-01 设计修订

按用户纠正将“GitHub 同时构建与发布”改为“GitHub 仅构建、GitCode 私有发行”。发布凭证和客户端分发鉴权独立设计；服务端代理仅为推荐方案，原仓库成员权限与灵感业务授权不能混同。版本号位置、组合命名和减少主线冲突的约束继续有效。

补充验收：无登录/无下载权限/凭证过期/仓库撤权；CI 不暴露 Token；普通 PR 不获得发布 Secret；下载重定向不泄漏私人头；附件真实权限和共享链接有效期；两个平台上传不完整时不启用更新；GitHub 与 GitCode tag 对应相同源码；代理 Range/大文件/缓存与票据失效行为。

GitCode 官方参考：
- https://docs.gitcode.com/en/docs/guide/
- https://docs.gitcode.com/docs/apis/get-api-v-5-repos-owner-repo-releases-latest/
- https://docs.gitcode.com/docs/apis/get-api-v-5-repos-owner-repo-releases-tag-upload-url/
- https://docs.gitcode.com/docs/apis/get-api-v-5-repos-owner-repo-releases-attach-files-file-name-download/


## 10. 2026-12-01 首期范围确认

用户明确要求先实现独立版本展示和发布构建，并测试最新 Release 读取；用户下载先由浏览器 GitCode 登录后手动进行。该首期范围获得确认并进入开发。服务端更新代理、用户 OAuth 绑定和后台自动下载仍为后续备选，不在本次已确认范围。首期 GitHub 推 tag 只构建；显式手动发布任务上传 GitCode pre，验收后再人工推广，避免依赖未验证的草稿 API。


## 11. 2026-12-01 GitCode 登录查看更新交互细化（已确认）

本节是首期手动下载方案的交互细化，用户于 2026-12-01 确认“可以，先这么改版”；不改变此前已确认的构建、发行身份和手动下载契约。用户希望自动读取不可用时，能引导登录并看到最新安装包。

### 11.1 页面与入口

更新面板常驻显示当前安装版本及“灵感版发行（GitCode）”。未获得有效最新版本时，最新版本栏显示“请到 GitCode 查看”，不用本机已安装版本代替，也不硬编码某次发布的版本号。提示“暂时无法自动获取更新信息。请登录 GitCode 查看最新版本并下载安装包。”主要按钮为“登录 GitCode 查看最新包”，次要按钮为“重新检查”。已有可信缓存时可显示“上次查询：版本号 · 时间”，明确它不是当前检查结果。

主要按钮复用桌面 open_app_link，在系统默认浏览器打开配置中的 GitCode releases 页面。未登录时由 GitCode 引导登录；已登录且有仓库权限时直接查看发行列表及最新版本附件；无仓库权限时由 GitCode 展示申请/联系管理员入口（若该实例提供）。不自行拼接未验证的登录 return 参数，不强迫已有会话重新登录。

浏览器登录后只承诺在 GitCode 页面看到并下载最新包；Swarm 不自动宣布已登录 GitCode、不收集浏览器 Cookie、不自动获得读取 Token，也不把系统浏览器登录当作后台授权完成。返回 Swarm 不显示误导性的“登录成功、已经最新”。

### 11.2 自动读取失败的状态

401/403、429、网络故障和没有可见 latest 都可以提供同一个手动查看入口，但保留准确的内部原因：429 是限流，不是无权限。普通用户界面采用中性说明，不把服务端机器人账号、原始报错堆栈或“你无权限”作为通用错误文案。只有经过服务端明确确认的访问拒绝才补充“请确认账号有仓库访问权限”。

限流遵循 Retry-After；没有该字段时采用退避，建议 1、5、15 分钟，并给手动检查设置短暂冷却，禁止固定高频重试。数据获取不可用不等于已是最新版本，不展示绿色更新完成状态。

### 11.3 若要求在 Swarm 内显示登录后的最新版本

需要另立后续授权接入：GitCode 用户 OAuth/个人授权，或服务端按已确认用户权限代理读取。此时才可以实现“登录授权 → 返回 Swarm → 自动刷新版本”。单纯系统浏览器登录不能满足这个闭环；灵感 SSO 与 GitCode 授权也不能混用。首期推荐继续使用系统浏览器查看和下载，避免在桌面内新增 GitCode 密码表单。

### 11.4 验收预期

覆盖匿名自动读取不可用、GitCode 已登录、有权限/无权限、429 冷却与退避、旧缓存标注、系统浏览器打开失败，以及回到 Swarm 不伪造授权状态。中文和英文同步。实施与验证结果维护在关联 F 文档，本节仅记录设计和确认。
