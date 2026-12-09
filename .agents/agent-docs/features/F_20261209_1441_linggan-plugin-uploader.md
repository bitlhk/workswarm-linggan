---
id: F_20261209_1441_linggan-plugin-uploader
title: 内置总 Skill 增加灵感广场插件上传
type: F
author: EagleZhou
author_email: zhousai5@huawei.com
designs: []
design_note: 用户明确要求新增上传 Skill，与现有创建能力放在同一总 Skill 下；明确上传意图不再重复确认，尽量复用登录状态。
modules:
  - jiuwenswarm/resources/agent/workspace/skills/workswarm-builtin
  - jiuwenswarm/server/runtime/marketplace
files:
  - jiuwenswarm/resources/agent/workspace/skills/workswarm-builtin/SKILL.md
  - jiuwenswarm/resources/agent/workspace/skills/workswarm-builtin/references/catalog.md
  - jiuwenswarm/resources/agent/workspace/skills/workswarm-builtin/references/capabilities/plugin-creator/SKILL.md
  - jiuwenswarm/resources/agent/workspace/skills/workswarm-builtin/references/capabilities/plugin-uploader/SKILL.md
  - jiuwenswarm/resources/agent/workspace/skills/workswarm-builtin/references/capabilities/plugin-uploader/references/publishing-login.md
  - jiuwenswarm/resources/agent/workspace/skills/workswarm-builtin/references/capabilities/plugin-uploader/scripts/upload_plugin.py
  - jiuwenswarm/server/runtime/marketplace/linggan_plugin_publish.py
  - tests/unit_tests/server/marketplace/test_linggan_plugin_publish.py
---

# 实施决定

`plugin-creator` 已归属 `workswarm-builtin`，不再增加总 Skill 或复制创建流程；新增同级 `plugin-uploader`，更新总入口、目录及创建能力的后续路由。沿用 F_20261209_1424 的 authorAccountId、authorName、linggan 元数据。上传以 ID 定位 canonical local 包，复用当前登录姓名和 ID，不要求手填作者。

2026-12-09 只读检查官方 registry-access 页面及 login.mjs：新包命名为 `@lg-数字ID/插件ID`，旧 scope 可以更新；凭据经 device 授权后交换为 npm Token，写入用户私有 npmrc，最长 15 分钟。此前创建阶段不拼包名的决定仍有效，上传阶段按已核实的平台规则分配新包名。未发现经过验证的桌面凭据直接兑换发布 Token 接口，不能把目录支持的 identity 请求头推断为发布授权。

明确“上传”即授权，Skill 不再次问是否确认；已有官方发布凭据直接复用，缺失/过期时说明平台发布授权要求。没有实现绕过平台授权或代替用户同意 device grant；不是出于 Skill 自动增加审批。只创建/修改不自动发布。

CLI 默认预览，`--publish` 才执行。原生校验和安全归档复用上游，临时快照 ZIP 内一个插件根目录，npm tgz 内 package.json/workswarm.zip/README.md；不引入 Node 依赖包，不修改用户全局 npm 配置。CLI 使用 npm 发布协议及官方 npmrc；Windows 直接调用 npm-cli.js，避免 batch 参数解析。发布禁用生命周期和 npm 内部自动重试。

发布前核对 npm whoami 与桌面当前 ID，更新时查实时作者，所有新建检查完整 npm 命名空间，禁止版本覆盖、自动 bump 或失败后悄悄切换新建。发送前复查桌面账号。上传结果以准确版本 sha512 integrity 复核，结果不明返回 unknown，不自动重试。成功后才回写本地发布身份与 marketplace origin，保留安装开关；并发编辑或本地回写错误不会改写已确认的远端成功事实。

# 验证与交付边界

新增功能测试包含实际 ZIP/tgz 打包、现有 npm 下载提取逻辑往返、预览无副作用与稳定摘要、当前作者与跨账号拒绝、同名冲突、不可验证归属、网络结果不明不重传、响应丢失但已提交的复核成功、发布期间并发编辑不覆盖。真实 npm 只做 offline dry-run 校验，确认 tgz 内容、包名版本与 integrity；不产生真实远端包。

首轮 13 项行为测试通过；增加真实 npm dry-run 时发现 npm 输出按包名嵌套，修正测试消费方式，未改变上传业务。创建/上传/npm 目录三组回归 63 项通过；随后修改全包存在性查询为只读流式响应、补充跨发布账号、已发布版本及本地回写失败用例，最终上传组 17 项全部通过，含真实 npm offline dry-run。CLI `--help` 可从实际 WorkSwarm Python 环境运行。未暂存与暂存空白检查通过（保留既有 CRLF）；新文件单独核对行尾与尾随空格。

尚未对真实平台执行 npm publish/device 授权，也未重启当前桌面或覆盖用户自定义 Skill。真实账号的发布权限、目录收录时延仍需授权后的真实上传验证。没有运行格式化、静态检查或前端构建，本次没有前端实现变化。源码改动未提交或推送。

# PR #14 复查修正

评审发现原并发保护只比较 manifest，漏掉能力文件单独变更。修复与验证见 B_20261209_1609_publish-content-guard；当前发送前和本地发布基线回写前均比较可发布材料的文件集合与内容摘要，远端成功和本地来源回写分别报告。此前“源码未提交或推送”是初次实施时的交付事实，后续已随 PR #14 提交。
