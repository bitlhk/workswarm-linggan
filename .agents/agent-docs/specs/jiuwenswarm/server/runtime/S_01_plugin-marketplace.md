---
id: S_01_plugin-marketplace
title: 插件市场列表归属与操作契约
type: S
author: lizhiyuan
author_email: lizhiyuan65@huawei.com
modules:
  - jiuwenswarm/common
  - jiuwenswarm/server/runtime
  - jiuwenswarm/channels/web/frontend
files:
  - jiuwenswarm/common/plugin_encoding.py
  - jiuwenswarm/common/plugin_mcp.py
  - jiuwenswarm/resources/agent/workspace/skills/workswarm-builtin/references/capabilities/plugin-creator/scripts/validate_plugin.py
  - jiuwenswarm/server/runtime/extension_package_manager.py
  - jiuwenswarm/channels/web/frontend/src/components/ConnectorMarket/MarketplacePage.tsx
  - jiuwenswarm/channels/web/frontend/src/components/ConnectorMarket/MyMarketCard.tsx
  - jiuwenswarm/channels/web/frontend/src/components/ConnectorMarket/MarketCard.tsx
  - jiuwenswarm/channels/web/frontend/src/components/ConnectorMarket/PluginDetailPage.tsx
  - jiuwenswarm/server/runtime/marketplace/npm_plugin_source.py
  - jiuwenswarm/server/runtime/marketplace/plugin_import_error.py
  - jiuwenswarm/channels/web/frontend/src/components/ConnectorMarket/UploadFileCreateModal.tsx
  - jiuwenswarm/channels/web/frontend/src/components/ConnectorMarket/index.tsx
  - jiuwenswarm/channels/web/frontend/src/stores/pluginPackageStore.ts
  - jiuwenswarm/channels/web/frontend/src/features/agentManagement/upload.ts
  - jiuwenswarm/channels/web/frontend/src/components/ConnectorMarket/LingganSquare.tsx
  - jiuwenswarm/channels/web/frontend/src/services/pluginPackagesApi.ts
  - jiuwenswarm/server/supervisor/worker_process.py
  - jiuwenswarm/agents/harness/common/tools/command_tools.py
  - jiuwenswarm/agents/harness/common/tools/bash_tool_safety.py
  - jiuwenswarm/common/builtin_skills.py
  - jiuwenswarm/resources/agent/workspace/skills/workswarm-builtin/references/capabilities/plugin-creator/scripts/validate_plugin_hot_load_worker.py
  - jiuwenswarm/server/runtime/marketplace/plugin_editing.py
  - jiuwenswarm/server/runtime/marketplace/linggan_plugin_publish.py
  - jiuwenswarm/resources/agent/workspace/skills/workswarm-builtin/references/capabilities/plugin-uploader/SKILL.md
  - jiuwenswarm/resources/agent/workspace/skills/workswarm-builtin/references/capabilities/plugin-uploader/scripts/upload_plugin.py
  - jiuwenswarm/resources/agent/workspace/skills/workswarm-builtin/references/capabilities/plugin-creator/SKILL.md
---

# 插件市场列表归属与操作契约

最近修订日期：2026-12-13。

## 范围与事实源

本契约适用于 `plugin_packages.list` 和 Web 的插件广场、我的插件、插件详情。
插件目录中的 `manifest.json` 仅证明存在包定义；安装状态来自 `marketplace.json` 的对应记录。
安装记录不存在时按未安装处理，不凭目录存在推断已安装，不清理用户草稿。

## 列表归属

- `filter=mine` 只返回已安装插件；本地草稿、未安装本地包和未完成安装的 Hub 包均不返回。
- `filter=builtin+hub` 继续提供广场目录，保留已安装与未安装插件。
- Hub 插件继续使用市场资产 ID 展示，以 `packageName` 关联本地目录，筛选不改变身份映射。
- 旧 `filter=local` 的兼容语义保持；专家、专家团、连接器列表不随插件规则改变。

## Web 操作

- 我的插件卡片提供“使用”，不得调用安装；依赖未就绪时可以进入详情处理连接。
- 广场未安装插件保留“安装”；已安装插件保留“使用”。
- 从我的扩展进入详情时不提供“安装”。实际使用仍要求插件已安装且依赖已就绪。
- 我的连接器继续保留其安装、连接、使用流程，不套用插件的按钮规则。

## 验证入口

后端通过插件本地列表与 Hub 聚合列表验证安装筛选、来源映射及兼容行为；
前端通过卡片与详情的渲染、点击行为验证操作限制，并覆盖广场及我的连接器对照。


## 灵感目录与安装来源

- 灵感广场使用 `/platform-catalog/api/packages?limit=50&platform=workswarm`，在服务端按平台筛选后分页；不再用旧 npm 搜索结果字段猜测平台。
- 桌面 SSO 可用时，每页目录请求通过已有 loopback 凭据桥重新获取登录凭据，并附加 `X-UAG-USER-IDENTITY`。仅发送到 `https://registry.linggan.top:443/platform-catalog/api/packages`，不跟随重定向，不扩展 MCP 的身份许可名单。显式启用 SSO 或存在凭据桥时，取凭据失败即阻止目录请求；SSO 关闭或未配置桌面 SSO 时继续匿名访问。npm 元数据与 tarball 下载不附加该身份头。
- 目录访问、npm 下载和灵感卡片状态聚合位于 `marketplace/npm_plugin_source.py`。下载后仍调用原生导入与安装检查，复用连接器检查、系统包冲突确认和失败回滚。
- 安装来源固定到 npm 包名、版本和内容摘要，更新使用明确版本；来源记录只证明本地安装状态，不冒充实际运行版本。
- 灵感卡片点击进入详情；未安装显示安装，可更新显示更新，否则显示不可重复安装的已安装按钮。最新版本和本地版本分别展示。
- 目录 DTO 保留 `displayName`、`authorName`、`authorAccountId` 字符串和 `catalogLabels` 字符串数组；缺失或非法类型分别归一为空字符串和空数组，标签数组忽略非字符串项。安装状态聚合不丢弃这些字段。
- 卡片标题优先取非空白 `displayName`，否则使用去掉 `@scope/` 的包名；搜索同时匹配完整包名、展示名和描述，安装、来源及版本标识仍使用完整包名。版本标签继续采用单行省略，不再显示作用域标签。
- 卡片在版本标签下方、介绍上方的元信息区域另起一行显示“作者：`authorName-authorAccountId`”，前缀使用中英文资源；仅一项存在时只显示该项，不附带多余连字符，两项均缺失则省略作者行。作者行允许长文本折行，灵感卡片高度随内容增长，不改变其他广场卡片的布局。
- 课程筛选复用插件广场的分类切换组件，依次为“全部 / 课程基线 / 课程开发 / 其他”，默认课程基线。前两类课程分别匹配 `course-baseline` 与 `course-development`；两者都有时可在两个课程页出现，两者都没有时归入其他，包括空标签和未知标签。课程筛选与搜索、安装状态筛选取交集，不增加目录请求。
- 新会话复用 0.2.10 原生 `default_enabled` 与会话禁用列表；仅开启包声明默认启用的插件，用户可手动切换。不迁入旧版安装即默认全开逻辑。

## 插件导入错误

- `plugin_packages.import_local` 保留 `payload.error` 原文。npm 返回 404 时提供 `payload.code=PLUGIN_NPM_NOT_FOUND`，请求异常或超时时提供 `PLUGIN_NPM_DOWNLOAD_FAILED`。本地目录 ID 冲突为 `PLUGIN_LOCAL_ID_CONFLICT`，内置或资源目录 ID 冲突为 `PLUGIN_BUILTIN_ID_CONFLICT`。ID 冲突不代表版本相同，安装校验和回滚规则保持不变。
- 导入弹窗优先按错误码展示当前语言的提示，兼容旧服务端错误文本。移除或更换文件、修改包引用和切换来源时清除旧提示，过期请求的结果不得覆盖新输入的状态。

## 灵感版创建 Skill 的编辑目标

- 本机工作进程通过 `JIUWENSWARM_EXECUTABLE` 为 `plugin-creator` 和 `plugin-uploader` 提供脚本入口。源码和 Wheel 使用启动服务的 `sys.executable`，保留虚拟环境路径。桌面版沿用内置后端。两项能力用绝对路径传递脚本，入口不可用时报告错误，不回退到系统 Python。
- 本机的 `bash`、`powershell` 和 `mcp_exec_command` 通过 `JIUWENSWARM_SESSION_WORKSPACE` 传递本次会话绑定的工作区。未绑定时清除继承的旧值。沙箱调用不注入本机路径。插件真实加载校验仅在该工作区的 `.logs/plugin-creator/` 下写入文件日志。没有绑定或路径不可用时只向控制台输出，不以脚本目录、当前命令目录或会话数据目录作为备用路径。
- 仅在内置 `plugin-creator`、`plugin-uploader` 升级时忽略 `_PLUGIN_VALIDATION_LOGS` 列出的七个历史日志路径。原日志随升级保留。其他新增文件或资源改动仍触发用户修改保护。
- create/update 仍代表用户制作意图。create 在 init 后准备作者和发布元数据；update 在修改前调用 `prepare_plugin_edit`，返回最终可写目录、ID、`cloned` 和 `registrationMode`。
- 作者 ID 与姓名从受保护的桌面身份桥接取得，使用当前登录用户 ID 和界面显示名，不要求用户填写。身份不可用不写文件。广场来源由市场 `origin.package/version` 定位，作者以在线目录为准；来源未知、作者缺失、查询失败或中途换号都不降级为原地更新。
- 自己的 local 插件原地更新；其他作者的插件、只读内置插件或明确要求另存的目标复制至新 local 目录。没有平台来源但有本地作者 ID 的包也按账号比较；无作者标识的本地自定义包沿用本地更新。
- 副本有独立 ID、目录、初始版本 `1.0.0` 和当前作者，默认不开启自动装备；能力内容及相对路径保留，忽略 Git、缓存、状态和 `.env`，拒绝链接跟随。原目录不变，既有目标不覆盖，复制失败只清理本次创建的目录。
- manifest 根 `authorAccountId/authorName` 保存作者；`linggan.publishMode` 表示平台新建或更新，`linggan.packageName` 仅在更新原平台包时保留完整 npm 名称，新包为空、由上传流程分配。副本的 `linggan.derivedFrom` 保存来源 ID、准确基线版本及可用的平台来源。此元数据不是远端授权。
- 用户意图为 update 的副本仍以 `registrationMode=create` 注册，不 bump；原地更新才 bump 一次。注册脚本保留自身及其他插件的已有灵感 `origin` 和时间信息，不把副本登记成原平台包的另一安装记录。
- 插件可发布文本统一使用无 BOM 的 UTF-8。按安全归档的收集规则处理常用文本扩展名和约定文件名，跳过图片等二进制资源及排除项。准备时只读解析旧清单，核对身份后仅转换最终可编辑目录，副本不改原包。准备结果的 `encodingConversions` 按相对路径列出原编码。
- 编辑完成后运行 `validate_plugin.py <最终目标绝对路径> --normalize-encoding`。在质量、结构和真实加载校验前，转换带 BOM 的 UTF-8、带 BOM 的 UTF-16 LE/BE 及可识别的 GBK/GB2312 文本。GBK 要求严格解码并回转一致，至少两个汉字落在 GB2312 汉字区，检测到混杂的 UTF-8 中文片段时停止。无法识别时报告文件路径，不用替代字符覆盖原件。所有文本成功解码后才逐个替换。
- 解码后若文本含空字符（U+0000），校验报告文件路径与 NUL 错误。其他控制字符原样保留，编码检查不判断各文件的语法。
- 默认校验不转换编码。预览和正式上传在读取源包及检查打包快照时复用相同编码检查，非规范文本须先在编辑准备阶段处理。预览不修改源包，正式发布成功后仍按原规则回写来源。
- 准备、校验、注册都不执行上传；独立上传 Skill 消费上述元数据，平台仍检查发布身份与权限。

## 灵感广场插件上传

- `workswarm-builtin` 的 `plugin-uploader` 与 `plugin-creator` 并列；CLI 调用 `marketplace/linggan_plugin_publish.py`，默认仅预览，`--publish` 才远端发布。用户明确上传即授权，无需重复确认。
- 创建、复制、编辑、上传共用 L0 编码及质量、L1 原始配置和包内引用、L2 Harness 离线解析及热加载校验。MCP 与 Skill、Tool、Rail 均可独立声明。临时副本加载其他组件时核对实际绑定名，校验不启动 MCP 命令、不连接服务。FAIL 或 PARTIAL 时保留原包并停止。通过后按 registrationMode 注册，只有原地更新才升版。上传的 `--for-upload` 仅改变后续提示，直接预览。预览和发布复查归档内的 MCP 配置及工具重名冲突。
- 插件 L2 热加载会解析已绑定的本地工具实例并检查 `invoke` 是否可调用。校验器不得试执行工具，即使空入参也可能启动服务或写入数据。保留 Rail 回调检查和卸载完整性检查。工具行为及返回值由独立功能测试验证。见 [插件预检误调用工具](../../../../bugfix/jiuwenswarm/resources/B_20261216_1808_plugin-preflight-tool-invocation.md)。
- stdio 必须在顶层声明 `command`。顶层和 `params` 中的启动字段分别校验，Harness 优先采用 `params` 中显式声明的值。`command` 和 `cwd` 必须是非空白字符串，`args` 必须是字符串数组（可省略或传空数组），`env` 的键和值都必须是字符串。`params.env` 和 `params.cwd` 也允许显式传 `null`。错误信息标明字段路径，预览和发布在申请临时发布权限及调用 npm 前停止。
- JSON 和 YAML 引用文件的同一个映射内禁止显式重复键。YAML 在展开 `<<` 前检查每个源映射，包括合并列表中的各项。允许显式字段覆盖合并的默认值。重复服务名报错包含引用路径和重复键名，不输出配置值。
- 作者必须与当前桌面登录 ID 一致，npm `whoami` 必须为 `studio_<ID>`。上传经 `linggan_publish_auth.py` 自动兑换临时发布权限：POST 固定 `https://registry.linggan.top/registry-access/exchange`，JSON 为 purpose=npm-publish、package=本次完整包名，X-UAG-USER-IDENTITY 为桌面凭据原值。
- 兑换响应必须为当前账号、目标包唯一范围、固定 registry/loginUrl、npm-login 类型及不超过 900 秒的有效期，再向固定 npm 登录地址 PUT 临时账号密码换 Token；不向登录地址或 npm 子进程传原始灵感凭据，授权网络请求不跟随重定向。独立临时 npmrc 在上传结束、失败或取消后删除，不读写用户全局 npmrc，不要求额外 device 授权；失败不回退其他账号的凭据。预览不发起兑换。
- create 使用 `@lg-<ID>/<plugin-id>`，存在则停止；update 使用元数据中的完整包名并从实时目录复核作者。准确版本存在则停止，不自动 bump 或覆盖。
- 复用安全归档，产物为 npm tgz 内的 `package/workswarm.zip`，ZIP 内仅一个插件根目录；npm 生命周期关闭，凭据及 npm 原始输出不回传。
- Windows 发布命中 `windows_npm_root()/bin/npm.cmd` 时，直接使用该根目录下 `global/node.exe` 和 `global/node_modules/npm/bin/npm-cli.js`，缺少任一文件即停止。其他 Node.js 安装保持原有解析方式。两种方式均绕过批处理参数解析。
- 远端准确版本的 sha512 integrity 匹配才为 published；失联或摘要不匹配为 unknown，不自动重试发布。成功后回写 manifest 发布身份及 marketplace origin，保留安装状态；并发修改不覆盖。
- 并发保护比较未改作者名的上传快照和当前可发布文件集合、内容摘要，复用安全归档的排除规则；发送前变化则停止发送，已发送并确认成功后变化则保留远端 published 事实并返回 localMetadataUpdated=false，不把未上传的能力文件修改标记为发布基线。此检查不替代外部编辑器的跨进程文件锁。
- 上传 Skill 将用户指定的“课程基线”和“课程开发”分别映射到 `course-baseline` 和 `course-development`。其他明确的标签 ID 按原值传递。每个 ID 对应一个 `--label`，预览与发布使用相同参数。省略参数延续默认行为，新包使用 `course-development`，更新保留已有标签并加入该标签。
- `upload_plugin(..., catalog_labels=[...])` 接受本次发布的完整标签集合。显式传入时仅提交指定 ID，去除首尾空白并按输入顺序去重。拒绝空列表或空白 ID，不校验标签是否存在或账号能否分配该标签。由广场决定是否接受，不自动改用默认分类重试。
- 预览的 `requestedCatalogLabels` 与 npm package.json 的 `catalogLabels` 一致。更新时始终复核作者与原目录标签，发送前原标签集合发生变化则停止。同名同版本目录记录包含全部目标标签时返回 catalogLabelsApplied=true，否则保持 published 并返回 catalogLabelsApplied=false。
- 标签只随 npm 发布提交。目录未收录、仍显示旧版、该版本缺少目标标签或回读失败时，上传 Skill 只说明包已发布、广场标签尚未确认，可稍后刷新。不访问标签管理接口，不单独写入标签，也不因标签未确认而重新发布或升版。
- 验证入口：`tests/unit_tests/server/marketplace/test_linggan_plugin_publish.py`。真实平台发布与授权仍需单独联调，单元测试不代表真实包已上架。


## 宿主与来源适配

灵感下载与更新由 `marketplace/linggan_plugin_update.py` 承担，复用宿主共享替换事务、依赖检查和回滚。
