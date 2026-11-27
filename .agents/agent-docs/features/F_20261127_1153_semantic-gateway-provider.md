---
id: F_20261127_1153_semantic-gateway-provider
title: 模型设置增加语义网关
type: F
author: EagleZhou
author_email: zhousai5@huawei.com
designs: []
design_note: 用户明确指定厂商名称、OpenAI 协议、默认地址和模型名，并要求只填写 API Key 与上下文长度。
modules:
  - jiuwenswarm/channels/web/frontend
  - jiuwenswarm/common
files:
  - jiuwenswarm/common/semantic_gateway_identity.py
  - jiuwenswarm/common/llm_provider_compat_patch.py
  - jiuwenswarm/channels/web/frontend/src/features/settings/modules/models/modelAdapters.ts
  - jiuwenswarm/channels/web/frontend/src/features/settings/modules/models/ModelProviderSelect.tsx
  - jiuwenswarm/channels/web/frontend/src/features/settings/modules/models/ModelDialog.tsx
  - jiuwenswarm/channels/web/frontend/src/features/settings/modules/models/modelVendorLabels.ts
  - jiuwenswarm/channels/web/frontend/src/features/settings/modules/models/modelPresentation.ts
---

# 模型设置增加语义网关

在其他厂商分组增加语义网关，复用现有厂商选择器、模型表单和模型卡片。通过宿主前端预设复用已有 OpenAI 保存与验证流程，持久化 vendor_key=semantic-gateway、plan=custom_api，编辑时可以重新定位该预设。默认模型名为 Auto-sr，地址为 https://sr.linggan.top/auto-sr/volcengine/v1。后端协议适配继续使用 OpenAI。厂商配置项只显示 API Key 与上下文长度，其他模型沿用原表单。

设置契约和模型保存回归 72 项通过，包含新厂商选择、固定地址和模型名、上下文长度保存及编辑回显。真实网关连接需要用户 API Key，本次未发送真实推理请求。

前端完整构建通过。使用隔离 Chrome 浏览器和模拟 WebSocket 接口，从设置页添加模型入口验证 1280px 与 420px 布局，确认只显示厂商、API Key 和上下文长度；保存时核对固定 OpenAI 协议、地址、Auto 模型和 512K 上下文参数，模型卡片展示及再次编辑回显通过。卡片名称自动使用语义网关，重复名称按序号区分。未改动真实用户模型配置，未验证真实网关推理。

按用户后续要求，将默认模型名及唯一模型选项调整为 Auto-sr；上述 Auto 的浏览器验证为更名前的历史证据。
更名后设置相关测试 72 项通过，前端完整构建及 git diff --check 通过。

按用户确认调整显示规则：语义网关新增配置的默认别名改用模型名 Auto-sr；重复配置保留数字后缀。已有别名为语义网关 / Semantic Gateway（含数字后缀）的记录在共享展示函数中显示实际模型名，不改写已保存数据；显式自定义别名和其他厂商不受影响。任务模型选择器与设置卡片复用该展示规则，厂商仍保留在辅助信息中。本段替代前述以厂商名作为新卡片名称的决策。相关展示测试 6 项、设置回归 72 项通过。
显示规则修订后，前端完整构建通过；隔离浏览器以模拟接口验证新卡片标题 Auto-sr、编辑回显、宽窄布局以及已有厂商别名的模型名展示均通过。

用户进一步确认工号即灵感用户 ID，请求头名称 X-Employee-Id。新增语义网关传输钩子，在现有 provider 兼容补丁安装入口注册，沿用原生 OpenAI 客户端连接池和 API Key 认证；只为固定 HTTPS 网关目标逐次读取当前桌面 /identity，不保存身份到模型配置，重定向离开网关时移除该头。未登录或无法获取身份时中止请求。前端表单没有新增字段。当前范围是原有 Chat Completions 流式与非流式调用；对应契约见 S_01_semantic-gateway-identity。

该身份变更通过 Python 定向回归 50 项（语义网关、SSO 身份桥接、provider 兼容及模型连接验证），包含原生 SDK 的真实流式/非流式请求组装与模拟 HTTP 响应、同一共享连接读取不同用户 ID、退出登录、目标范围、重定向与保留 Authorization。使用当前运行桌面的真实受保护身份桥接核对请求头与用户 ID 相等，不打印身份或凭证，未向真实网关发起模型请求。git diff --check 通过。该变更需要重启 Python 后端/桌面应用后生效，尚未重启运行实例。