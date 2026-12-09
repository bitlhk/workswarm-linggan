---
id: B_20261208_2220_welcome-banner-clipping
title: 首页欢迎气泡顶部遮挡修复
type: B
author: EagleZhou
author_email: zhousai5@huawei.com
modules:
  - jiuwenswarm/channels/web/frontend/src/components/ChatPanel
  - jiuwenswarm/channels/web/frontend/src/hooks
files:
  - jiuwenswarm/channels/web/frontend/src/components/ChatPanel/ChatPanel.css
  - jiuwenswarm/channels/web/frontend/src/hooks/useResponsive.ts
  - jiuwenswarm/channels/web/frontend/tests/welcomeBubblePosition.test.mjs
designs: []
design_note: 用户截图明确显示气泡被顶部裁切，本次为局部布局缺陷修复，无独立设计。
---

# 现象与根因

用户提供的 Windows 桌面截图中，欢迎页右上方气泡的上半部分位于内容视口之外。气泡相对输入框绝对定位为 `top: -155px`，没有参与首页纵向空间计算。欢迎页固定 `height: 100%` 并将标题、输入框和推荐区居中；推荐区至少占据 194px，高度不足时内容被向上挤压，顶部也未预留气泡空间。

# 修复决策

第一版预留 128px 顶部空间并让内容自然滚动，用户刷新后确认遮挡消失，但明确要求首页不滚动。因此该方案被后续调整替代，不再保留大块顶部留白。

当前方案仅对普通欢迎页及其父级锁定可用高度、关闭滚动，缩减纵向留白并移除推荐区固定最小高度。窗口高度不超过 600px 时最多显示两条推荐，不超过 450px 时隐藏推荐区，保留核心输入。专家团创建页和有消息的聊天滚动保持原样。

用户进一步要求优先减少下方空白，因此普通欢迎页改为非对称留白：顶部为 `clamp(24px, 12vh, 112px)`，底部为 12px，在现有居中布局内把内容整体稍向下移。保持无滚动及气泡边界保护，不再增加大块固定底部占位。

复用原有气泡 ResizeObserver，根据实际滚动容器顶部和输入框位置调整气泡 top，至少保留 12px 顶部间距；默认仍使用 -155px。额外观察欢迎区、输入框、气泡和推荐区的尺寸变化，使窗口尺寸、语言或推荐区高度变化后重新定位。没有增加网络请求或轮询。

# 验证与限制

在 `feat/linggan-0.2.10` 本地内置扩展实验候选上修改。第一版直接 Vite 生产构建通过，用户确认刷新后遮挡消失。当前无滚动方案的 Node 行为测试通过，验证正常顶部偏移、空间不足时保留 12px 间距、缩窄窗口横向定位、推荐区尺寸观察及卸载清理；测试采用模拟几何数据，不能替代真实排版验证。当前候选直接 Vite 生产构建通过，耗时 96 秒，本地静态资源已更新。没有新增业务文案，未运行格式化或静态检查。遵守用户要求，不操作或读取桌面页面；最终视觉效果需用户刷新后确认。极矮窗口或大量输入附件的完整展示未验证。
