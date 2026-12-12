---
id: F_20261209_1817_default-course-development-label
title: 插件发布后默认分配课程开发分类
type: F
author: EagleZhou
author_email: zhousai5@huawei.com
designs: []
design_note: 用户要求上传插件默认带 course-development，首次管理接口 403 后暂停；用户确认权限问题已修复并要求复测后继续落实。
modules:
  - jiuwenswarm/server/runtime/marketplace
  - jiuwenswarm/resources/agent/workspace/skills/workswarm-builtin/references/capabilities/plugin-uploader
files:
  - jiuwenswarm/server/runtime/marketplace/linggan_catalog_labels.py
  - jiuwenswarm/server/runtime/marketplace/linggan_plugin_publish.py
  - jiuwenswarm/resources/agent/workspace/skills/workswarm-builtin/references/capabilities/plugin-uploader/SKILL.md
  - jiuwenswarm/resources/agent/workspace/skills/workswarm-builtin/references/capabilities/plugin-uploader/scripts/apply_default_labels.py
  - tests/unit_tests/server/marketplace/test_linggan_catalog_labels.py
  - tests/unit_tests/server/marketplace/test_linggan_plugin_publish.py
---

# 事实、决定与边界

首次只读探测 /platform-catalog/api/manage 返回 MANAGER_REQUIRED，当时没有修改标签或代码。平台更新后 GET 返回 200，subject=studio_724、canManageLabels=false、assignableLabels=[course-development]。复用官方 manager.js 的 GET/revision/POST action=assign 契约，只分配已有标签，不要求全局管理员权限。

分类是平台独立配置，不向 npm package.json 添加一个未确认可消费的字段冒充分类成功。独立模块在确认远端发布成功后 GET 当前标签、保留原标签并补 development、带 revision 提交，再 GET 确认。范围仅本次包，不覆盖全局 packages 或 labels。所有凭据限定到固定 HTTPS 端点，不跟随重定向；核对 subject、可分配标签和当前登录账号，实际归属仍由平台判断。

一个明确 409 允许重新读取后再合并提交一次；网络响应不明只读取确认，不重复写入。标签失败仍保留 published 和本地来源回写结果，单独返回 catalogLabelsApplied=false，避免误导调用方重新上传不可覆盖的版本。新增 apply_default_labels.py 作为只补分类的恢复入口。

不修改现有课程基线或其他分类策略，不回填全部旧包，不自动创建全局标签，不改变包版本或 tarball 摘要。新建和更新上传都补默认标签；已带标签则只读返回。

# 验证

首轮分类与上传 38 passed，覆盖保留旧标签、幂等、revision 并发合并、有限冲突重试、响应丢失复核、错误/重定向/权限/换号、服务未保存，以及已发布但分类失败不重新上传。最终分类/上传/发布授权/编辑准备/npm 目录与下载五组定向回归 112 passed。

真实 CLI 仅给先前用户授权发布的测试包 @lg-724/linggan-workflow-smoke-20261209-174040 设置分类，成功复读返回 course-development，随后真实目录 API 也返回同一标签。版本仍是 1.0.0，没有再次发布，未操作其他插件或界面。

源码和 Skill/中英文说明/spec 已同步；没有改依赖、重启桌面、运行格式化或静态检查，未提交或推送。

## 发布入参更新

平台确认发布入参为 npm package.json 顶层的 `catalogLabels`。旧流程曾在真实冒烟上传中先确认包发布、随后单独补设标签。当前实现改为新建时随包提交默认分类，更新时合并已有目录标签；发布后从目录按包名、版本和目标标签复核。目录同步期间维持 published 状态并提示刷新。独立管理命令继续用于已收录包的补设。

上传和分类两组定向测试共 40 项通过。真实 npm CLI 对本地临时 registry 的发布请求也携带了该版本的 `catalogLabels`。本轮未对生产广场新增发布。
