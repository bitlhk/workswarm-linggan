A calm, trustworthy, jargon-free plugin upgrade and version release confirmation view for bank relationship managers (Tab 3: 升级与发布).

**DESIGN SYSTEM (REQUIRED):**
- Platform: Web, Desktop-first (1320px fluid container)
- Theme: Light Minimalist Sci-Tech Precision
- Background: Cool Alabaster Frost (#f5f8fc) with subtle micro-dot grid
- Surface: Pure Crisp White (#ffffff) cards with 1px Slate Hairline (#d7e2f0)
- Primary Accent: Institutional Electric Cobalt (#1d4ed8) for primary upgrade CTA and selected mode card
- Functional States: Amber Caution (#92400e / #fffbeb) for pending upgrade badge, Emerald Success (#065f46 / #ecfdf5) for verified compliance
- Typography: Plus Jakarta Sans + PingFang SC, JetBrains Mono tabular-nums for version numbers and scores
- Icons: Crisp vector SVG icons only (zero emojis)

**Page Structure:**
1. **Sticky Navigation Bar & Unified Run Workspace Shell Header:** Same topbar and workspace shell header with "已完成" pill, generously padded quick experiment switcher dropdown, and 3-stage tabs with "3. 升级与发布" active.
2. **Main Publish & Upgrade Card:**
   - Card header: Title "升级或发布新版本", 1-line subtitle "支持原地热升级当前助手或导出独立安装包；升级前自动完整备份原版，随时可一键回滚", right-aligned ghost button "← 返回结论与差异".
   - **3-Column Release Summary Strip** (single source of status — NO duplicated amber status banner below):
     1) "1. 拟升级版本" — "第 1 轮路线 2（93 分 · 较原版 +7）"
     2) "2. 目标业务助手" — "客户经理助手（当前 v0.1.4 → 升级后 v0.1.5）"
     3) "3. 本机生效状态" — amber highlight "当前仍为优化前原版"
   - **2-Column Mode Selector Radio Cards:**
     - Left selected card: "原地升级当前助手（推荐）" — "自动完整备份原版并递增版本号，新开对话立即生效，支持随时一键回滚".
     - Right unselected card: "发布为独立新版本" — "保留本机当前原版不变，经完整门禁核验后生成可分发安装包".
   - **Plain-Language Change Summary Strip:** Clean 2-column business summary ("本次优化能力项：产品对比通识框架规则、双渠道合规话术规则", "版本变更与安全保障：v0.1.4 → v0.1.5 · 合规红线 0 触发 · 已预留一键回滚备份"), plus a subtle collapsed text link "展开技术核验详情（文件清单与校验摘要）" keeping raw filenames and internal IDs out of primary view.
   - **Human Verification Checklist:** Two spacious checkbox rows:
     1) "我已核对优化前后的效果对比，确认新版本更贴合业务需要"
     2) "我了解升级或恢复后需新开对话生效，且旧版已自动备份随时可一键恢复"
   - **Clean Action Footer:** Left-aligned "升级前预检" and "刷新生效状态" ghost buttons, prominent primary button "确认升级助手（升至 v0.1.5）", and subtle rose-outline "一键恢复原版" button. Zero global R&D audit tables below this card.
