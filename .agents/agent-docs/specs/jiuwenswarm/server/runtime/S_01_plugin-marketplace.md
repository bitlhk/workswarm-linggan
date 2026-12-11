---
id: S_01_plugin-marketplace
title: 插件市场列表归属与操作契约
type: S
author: lizhiyuan
author_email: lizhiyuan65@huawei.com
modules:
  - jiuwenswarm/server/runtime
  - jiuwenswarm/channels/web/frontend
files:
  - jiuwenswarm/server/runtime/extension_package_manager.py
  - jiuwenswarm/channels/web/frontend/src/components/ConnectorMarket/MarketplacePage.tsx
  - jiuwenswarm/channels/web/frontend/src/components/ConnectorMarket/MyMarketCard.tsx
  - jiuwenswarm/channels/web/frontend/src/components/ConnectorMarket/MarketCard.tsx
  - jiuwenswarm/channels/web/frontend/src/components/ConnectorMarket/PluginDetailPage.tsx
  - jiuwenswarm/server/runtime/marketplace/npm_plugin_source.py
  - jiuwenswarm/channels/web/frontend/src/components/ConnectorMarket/LingganSquare.tsx
  - jiuwenswarm/channels/web/frontend/src/services/pluginPackagesApi.ts
  - jiuwenswarm/server/runtime/marketplace/plugin_editing.py
  - jiuwenswarm/server/runtime/marketplace/linggan_plugin_publish.py
  - jiuwenswarm/server/runtime/marketplace/linggan_catalog_labels.py
  - jiuwenswarm/resources/agent/workspace/skills/workswarm-builtin/references/capabilities/plugin-uploader/SKILL.md
  - jiuwenswarm/resources/agent/workspace/skills/workswarm-builtin/references/capabilities/plugin-uploader/scripts/apply_default_labels.py
  - jiuwenswarm/resources/agent/workspace/skills/workswarm-builtin/references/capabilities/plugin-creator/SKILL.md
---

# 插件市场列表归属与操作契约

最近修订日期：2026-12-09。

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

## 灵感版创建 Skill 的编辑目标

- create/update 仍代表用户制作意图。create 在 init 后准备作者和发布元数据；update 在修改前调用 `prepare_plugin_edit`，返回最终可写目录、ID、`cloned` 和 `registrationMode`。
- 作者 ID 与姓名从受保护的桌面身份桥接取得，使用当前登录用户 ID 和界面显示名，不要求用户填写。身份不可用不写文件。广场来源由市场 `origin.package/version` 定位，作者以在线目录为准；来源未知、作者缺失、查询失败或中途换号都不降级为原地更新。
- 自己的 local 插件原地更新；其他作者的插件、只读内置插件或明确要求另存的目标复制至新 local 目录。没有平台来源但有本地作者 ID 的包也按账号比较；无作者标识的本地自定义包沿用本地更新。
- 副本有独立 ID、目录、初始版本 `1.0.0` 和当前作者，默认不开启自动装备；能力内容及相对路径保留，忽略 Git、缓存、状态和 `.env`，拒绝链接跟随。原目录不变，既有目标不覆盖，复制失败只清理本次创建的目录。
- manifest 根 `authorAccountId/authorName` 保存作者；`linggan.publishMode` 表示平台新建或更新，`linggan.packageName` 仅在更新原平台包时保留完整 npm 名称，新包为空、由上传流程分配。副本的 `linggan.derivedFrom` 保存来源 ID、准确基线版本及可用的平台来源。此元数据不是远端授权。
- 用户意图为 update 的副本仍以 `registrationMode=create` 注册，不 bump；原地更新才 bump 一次。注册脚本保留自身及其他插件的已有灵感 `origin` 和时间信息，不把副本登记成原平台包的另一安装记录。
- 准备、校验、注册都不执行上传；独立上传 Skill 消费上述元数据，平台仍检查发布身份与权限。

## 灵感广场插件上传

- `workswarm-builtin` 的 `plugin-uploader` 与 `plugin-creator` 并列；CLI 调用 `marketplace/linggan_plugin_publish.py`，默认仅预览，`--publish` 才远端发布。用户明确上传即授权，无需重复确认。
- 作者必须与当前桌面登录 ID 一致，npm `whoami` 必须为 `studio_<ID>`。上传经 `linggan_publish_auth.py` 自动兑换临时发布权限：POST 固定 `https://registry.linggan.top/registry-access/exchange`，JSON 为 purpose=npm-publish、package=本次完整包名，X-UAG-USER-IDENTITY 为桌面凭据原值。
- 兑换响应必须为当前账号、目标包唯一范围、固定 registry/loginUrl、npm-login 类型及不超过 900 秒的有效期，再向固定 npm 登录地址 PUT 临时账号密码换 Token；不向登录地址或 npm 子进程传原始灵感凭据，授权网络请求不跟随重定向。独立临时 npmrc 在上传结束、失败或取消后删除，不读写用户全局 npmrc，不要求额外 device 授权；失败不回退其他账号的凭据。预览不发起兑换。
- create 使用 `@lg-<ID>/<plugin-id>`，存在则停止；update 使用元数据中的完整包名并从实时目录复核作者。准确版本存在则停止，不自动 bump 或覆盖。
- 复用安全归档，产物为 npm tgz 内的 `package/workswarm.zip`，ZIP 内仅一个插件根目录；npm 生命周期关闭，凭据及 npm 原始输出不回传。
- 远端准确版本的 sha512 integrity 匹配才为 published；失联或摘要不匹配为 unknown，不自动重试发布。成功后回写 manifest 发布身份及 marketplace origin，保留安装状态；并发修改不覆盖。
- 并发保护比较未改作者名的上传快照和当前可发布文件集合、内容摘要，复用安全归档的排除规则；发送前变化则停止发送，已发送并确认成功后变化则保留远端 published 事实并返回 localMetadataUpdated=false，不把未上传的能力文件修改标记为发布基线。此检查不替代外部编辑器的跨进程文件锁。
- 新建/更新确认 published 后，由 `linggan_catalog_labels.py` 给目标包确保 `course-development` 标签，保留已有分类。预览仅返回 requestedCatalogLabels，不读写分类接口；没有确认发布的 unknown/error 不分配标签。
- 分类 GET/POST 仅访问固定 `/platform-catalog/api/manage`，逐次读取桌面原始凭据，禁止重定向；核对 subject、标签存在性与 assignableLabels/canManageLabels，不以管理员权限创建标签。POST 只提交 action=assign、目标 package、合并 labels 和 GET 得到的 revision，不覆盖全局配置。
- 一个确定的 409 冲突允许复读合并后重试一次；响应不明只复读确认，不盲目重发。确认所有拟保留标签后才返回 catalogLabelsApplied=true/实际 catalogLabels。分类失败不改写 published 事实，返回 catalogLabelsApplied=false/catalogLabelError；只重试 `apply_default_labels.py`，不重新上传包。
- 验证入口：`tests/unit_tests/server/marketplace/test_linggan_plugin_publish.py`。真实平台发布与授权仍需单独联调，单元测试不代表真实包已上架。


## 宿主与来源适配

灵感下载与更新由 `marketplace/linggan_plugin_update.py` 承担，复用宿主共享替换事务、依赖检查和回滚。旧审计查看包退役由 `extensions/linggan/legacy_packages.py` 承担；原公开入口仅转发，不保留第二份实现。
