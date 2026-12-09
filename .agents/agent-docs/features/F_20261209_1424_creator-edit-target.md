---
id: F_20261209_1424_creator-edit-target
title: 插件创建 Skill 的作者归属和编辑目标准备
type: F
author: EagleZhou
author_email: zhousai5@huawei.com
designs: []
design_note: 用户在会话明确确认保留 create/update、由后台对其他作者准备副本，并要求作者 ID 和作者姓名取当前灵感登录信息；按最后确认方案实施。
modules:
  - jiuwenswarm/resources/agent/workspace/skills/workswarm-builtin/references/capabilities/plugin-creator
  - jiuwenswarm/server/runtime/marketplace
  - jiuwenswarm/common
  - jiuwenswarm/channels/desktop
files:
  - jiuwenswarm/server/runtime/marketplace/plugin_editing.py
  - jiuwenswarm/resources/agent/workspace/skills/workswarm-builtin/references/capabilities/plugin-creator/SKILL.md
  - jiuwenswarm/resources/agent/workspace/skills/workswarm-builtin/references/capabilities/plugin-creator/references/linggan-editing.md
  - jiuwenswarm/resources/agent/workspace/skills/workswarm-builtin/references/capabilities/plugin-creator/references/manifest-spec.md
  - jiuwenswarm/resources/agent/workspace/skills/workswarm-builtin/references/capabilities/plugin-creator/scripts/prepare_plugin_edit.py
  - jiuwenswarm/resources/agent/workspace/skills/workswarm-builtin/references/capabilities/plugin-creator/scripts/register_plugin.py
  - jiuwenswarm/common/uag_identity.py
  - jiuwenswarm/channels/desktop/electron/linggan_sso.cjs
  - tests/unit_tests/server/marketplace/test_plugin_editing.py
  - tests/unit_tests/common/test_uag_identity.py
  - tests/electron/linggan_sso.test.cjs
---

# 实施范围与决定

本次是创建流程的新决定，与广场卡片展示的 F_20261209_0929 独立。此前“不同作者就把 Skill mode 改为 create”的讨论方案不采用；最终保留用户 create/update 意图，后台准备实际编辑目标。

准备能力在 runtime marketplace 模块实现，Skill 的小型 CLI 直接调用它，不新增 Gateway 路由。update 时查来源和作者，自己的 local 包就地修改，其他作者或内置只读包复制后修改；调用方始终使用返回的 path 和 registrationMode。create 在原 init 后补充作者元数据。后台不执行发布、注册或模型推理，既有校验和注册顺序不变。

作者从受保护身份桥接一次响应中读取 ID 和姓名；桥接复用桌面已经显示的名字，不增加 auth.me 查询。原 ID 消费方兼容，不增加 Trace 作者姓名。来源目录查询后再次检查账号及源 manifest，防止等待期间换号或覆写并发修改。

副本独立 ID/目录、版本 1.0.0、默认不自动装备，保留能力和内部相对路径；不自动重命名所有工具，是否可同时启用仍由现有组件校验决定。复制失败清理本次独占创建目录，已有目录不覆盖。忽略 `.git`、`__pycache__`、`.state`、`.env`，拒绝跟随链接。

不按当前 ID 拼造 `@lg-ID/...` 作为发布包名，因为平台已有多种 scope。新发布目标留空，由未来上传流程分配；已发布更新保留精确 npm 名称。元数据置于现有 manifest 的作者字段和独立 linggan 命名空间，不另建发布文件。实际远端权限始终由平台判定。

注册脚本原实现会在登记任何包时清掉已有 origin；本轮保留自身和无关插件的 canonical origin/时间信息，否则后续无法再识别原发布包。原导入摘要仍表示基线，不被本地优化重算覆盖。

# 验证

Windows、工作区原有 Python 3.11 环境，未更新依赖。定向回归 92 项通过：编辑准备 17 项、身份读取、语义网关、Trace 身份及灵感目录；Electron SSO 14 项通过。编辑准备覆盖自己的原地更新、他人自动复制、只读包、本地作者、初始化、缺身份/缺作者/目录失败、换号、路径/覆盖拒绝、复制失败清理，以及注册的来源保留与副本不重复 bump。包含在隔离数据目录通过真实 Core 加载/卸载生成副本的子进程验证，不使用真实模型或业务工具。

本次未执行格式化或静态分析。现有 Skill Markdown 的 CRLF 按原样保留，差异空白检查以 `core.whitespace=cr-at-eol` 识别既有行尾；不是批量格式化。此轮没有前端代码变化，不重复 Vite 构建。

# 交付边界

已实现源码与测试。尚未在用户当前登录桌面中完整重启并执行新 Skill，也未覆盖真实模型对 Skill 决策文案的遵从率；真实源包发布和上传 Skill 不属于本轮。读取姓名需要新 Electron 身份桥接生效，旧主进程仍只有 ID 时姓名为空。没有修改用户已安装插件或自动同步覆盖用户自定义 Skill；源码资源随原有内置资源初始化/升级流程交付。新代码与协议见 S_01_plugin-marketplace、S_01_linggan-sso。
