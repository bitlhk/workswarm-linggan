---
id: F_20261209_1202_linggan-catalog-identity
title: 灵感广场目录请求传递桌面登录身份
type: F
author: EagleZhou
author_email: zhousai5@huawei.com
designs: []
design_note: 用户明确要求在 feat/linggan-0.2.10 为灵感广场接口附加 X-UAG-USER-IDENTITY，复用已有桌面凭据桥，无独立设计。
modules:
  - jiuwenswarm/server/runtime/marketplace
files:
  - jiuwenswarm/server/runtime/marketplace/npm_plugin_source.py
  - tests/unit_tests/server/marketplace/test_npm_plugin_source.py
---

# 背景与决策

灵感目录原先使用普通 httpx 客户端，未读取桌面登录凭据。此次只在目录客户端安装请求 hook，复用 `uag_identity._credential()` 的 loopback 校验与错误脱敏；每页发送前读取当前凭据，不在模块中缓存。身份值与 UAG 一致，使用登录凭据而非账号 ID。

固定 HTTPS 域名、有效端口及目录路径匹配后才取凭据；保留禁止重定向。显式关闭 SSO 时匿名访问；未启用 SSO 且没有桌面桥时也保留原行为。显式启用或已有桌面桥时，凭据缺失、无效、过期均阻止目录发送，不降级为匿名目录。

没有把 registry 加进全局 UAG 许可名单：本需求仅涉及目录接口，不应使该域名的所有工具请求或 npm 下载自动携带身份。不把凭据交给前端或写入插件配置。原有卡片展示与分类修改继续保留。

当前契约见 [插件市场规约](../specs/jiuwenswarm/server/runtime/S_01_plugin-marketplace.md)。

# 验证

候选为 `feat/linggan-0.2.10` 的本次工作区差异，基于已有卡片展示修改继续实施。Windows 本地激活该工作区 `.venv` 并设置源码 `PYTHONPATH` 后执行：

`python -m pytest -o addopts='' tests/unit_tests/server/marketplace/test_npm_plugin_source.py tests/unit_tests/common/test_uag_identity.py -q`

62 项通过。通过 MockTransport 从 `list_linggan_plugins()` 实际组装的 HTTP 客户端取证：分页分别收到不同的当前凭据，loopback 桥鉴权正常，SSO 关闭与未配置时匿名，启用但无桥、过期和非法凭据时不发送目录请求，307 不发往外部地址。既有 npm 导入测试确认两种 registry 的元数据与 tarball 均无身份头；既有 UAG 行为回归通过。

未执行真实账号及线上目录联调；未运行格式化、静态检查或无关前端测试。后续修改目录客户端、凭据桥或 SSO 启用判定需重验上述场景。
