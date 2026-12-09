---
id: B_20261209_1748_creator-windows-directory-identity
title: Windows 原生解析路径误判插件本地归属
type: B
author: EagleZhou
author_email: zhousai5@huawei.com
designs: []
design_note: 用户要求真实测试插件创建和上传时发现的 Windows 路径身份缺陷；修复以符合既有创建/更新归属约定，无独立设计。
modules:
  - jiuwenswarm/server/runtime/marketplace
files:
  - jiuwenswarm/server/runtime/marketplace/plugin_editing.py
  - tests/unit_tests/server/marketplace/test_plugin_editing.py
---

# 现象与根因

真实桌面链路中，初始化产生的 local 插件被 prepare create 拒绝。原生 extension_package_manager 将 Windows 路径变成带扩展长度前缀的形式，而 get_local_root 返回普通路径；Path 文本比较把同一目录误判为不同目录。自己的插件 update 同样会错误地生成副本。此前 fixture 返回普通路径，未覆盖原生解析器的行为。

# 修复决定

保留上游原生解析器及路径函数，用 local_root 存在性和 source.parent.samefile(local_root) 判断目录身份。不要通过手工删前缀改写原生路径，也不修改用户目录结构。local 根不存在时仍按非本地来源处理，原有只读、路径逃逸及作者规则继续生效。

新增 create/update 两项回归，走真实 _resolve_package_dir 而不是替代路径函数；修复前两项失败，修复后创建准备组 19 passed。

# 真实链路证据

- 后台重启当前桌面后，从缓存恢复登录并通过新桥接取得周赛 / 724；没有操作界面或重复输入密码。
- 测试包 linggan-workflow-smoke-20261209-174040 完成原初始化、作者准备、内容填充、产品校验及真实热加载、本地注册；原有注册项逐条保持。
- 真实发布 @lg-724/linggan-workflow-smoke-20261209-174040@1.0.0；兑换和发布无需用户点授权链接，本地 manifest/origin 回写成功。
- 从 registry 下载并验证完整性，包内文件与发布前逐项 SHA-256 一致。桌面后台“我的扩展”能查到已安装记录，包默认不启用。
- 新建隔离测试会话 web_linggan_workflow_smoke_20261209_174040，明确只选择该插件并关闭 MCP，真实模型返回 LINGGAN_PLUGIN_WORKFLOW_OK；本地 history 保存该输出和 runtime.equipment 的 1.0.0。
- 广场已收录，作者姓名/ID 和版本正确。npm 版本元数据包含 displayName，但 platform-catalog 对本包返回空展示名，现有前端按包名回退；这是待平台侧核实的投影差异，本轮没有为它修改 Swarm 标题回退逻辑。

无凭据报告与日志位于系统 Temp：swarm-create-upload-live-state.json、swarm-create-upload-*.log；远端测试包、本地测试插件及测试会话保留供用户检查。测试没有业务工具或客户数据，没有重写现有插件。

# 验证与交付边界

创建准备/上传/发布授权/npm 目录与下载四组最终回归 95 passed。重启后的运行时 workswarm-builtin 总入口、创建 Skill、上传 Skill 及上传脚本与当前源码逐文件一致。未运行格式化、静态检查或前端构建；本轮修复未提交或推送。真实流程通过 Skill 的脚本执行，另验证了模型使用生成插件；没有让模型自主执行创建和发布全过程。
