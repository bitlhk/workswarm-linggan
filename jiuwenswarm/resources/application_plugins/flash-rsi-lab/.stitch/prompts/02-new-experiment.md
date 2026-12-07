A minimalist sci-tech, low-friction 3-step experiment creation page for bank relationship managers, eliminating nested colored boxes and duplicated prompts.

**DESIGN SYSTEM (REQUIRED):**
- Platform: Web, Desktop-first (1320px fluid container)
- Theme: Light Minimalist Sci-Tech Precision
- Background: Cool Alabaster Frost (#f5f8fc) with subtle micro-dot grid
- Surface: Pure Crisp White (#ffffff) cards with 1px Slate Hairline (#d7e2f0), zero nested colored outer wrappers
- Primary Accent: Institutional Electric Cobalt (#1d4ed8) for primary CTA and highlighted judge model card
- Text Primary: Obsidian Ink (#0f172a); Text Secondary: Graphite (#334155)
- Typography: Plus Jakarta Sans + PingFang SC, JetBrains Mono tabular-nums for 100-point weights (12px minimum floor)
- Icons: Crisp 1.5px vector SVG icons only (strictly ZERO emojis)

**Page Structure:**
1. **Sticky Navigation Bar:** Same FinRSI minimalist geometric logo, "概览", "发起新优化" (active), "实验记录", and "切换深色外观" button.
2. **Consolidated Compact Header & Context Strip:** Left-aligned "发起一次优化实验", right-aligned compact inline 3-step indicator ("① 选模型 → ② 确认对话 → ③ 确认100分标准"), plus a single-line dismissible context strip ("已自动带入刚才的客户经理助手对话 · 共 2 轮连续问答").
3. **Step 1 Card — 选择所用模型:** Asymmetric 2-column grid. Left emphasized card ("评价模型 · 核心") with dropdown "deepseek-v4.1-flash" and 1-line note "负责解析评分文档、二次修订及严格打分"; right stacked compact selectors for "助手回答模型" and "改进思路模型", plus inline "记住本次配置" checkbox and "刷新模型" ghost button.
4. **Step 2 Card — 确认优化任务:** Single clean conversation selector dropdown ("我 15 分钟后要电话联系林云岚（CUST-012302），给出核心画像与回访话术") with inline metadata pills ("目标助手：客户经理助手", "2 轮连续对话", "素材已就绪") and a collapsed "展开预览对话原文" disclosure toggle (NO duplicated prompt text box).
5. **Step 3 Card — 确认 100 分分类评分标准:** Single crisp white card (flat 1px border, NO green outer wrapper).
   - Header: "按什么标准评好坏（总分 100 分）", pill "已绑定评价模型：deepseek-v4.1-flash", emerald validation pill "合计 100 / 100 分", and right-aligned button "上传 / 更换评分文件".
   - Segmented horizontal 4-color proportional bar showing 25% / 35% / 25% / 15%.
   - 4 crisp border-divided category rows with aligned tabular numeric inputs and percentage labels:
     1) "客户画像与需求核实" | "25 分" | "占 25%"
     2) "适当性与数据诚实边界" | delta pill "原 24 → 35 分" | "35 分" | "占 35%"
     3) "产品对比框架与逻辑完整" | delta pill "原 28 → 25 分" | "25 分" | "占 25%"
     4) "双渠道合规话术与闭环" | delta pill "原 20 → 15 分" | "15 分" | "占 15%"
   - Hairline-divided refinement strip: "让评价模型二次微调标准", 3 clean vector-icon suggestion chips ("提高合规占比", "细化评分维度", "补充一票否决红线"), clean text input area, and secondary-primary outline button "由评价模型二次修改".
   - Confirmation checkbox row: "我已核对以上分类名称、分值分配（总分 100 分）及底线红线，确认以此作为本次实验的冻结评分标准".
   - Collapsed disclosure bar: "高级演进设置（默认 2 轮 · 每轮 3 路防退化）".
6. **Sticky Bottom Launch Bar:** Left readiness status ("3 步核验已完成 · 将自动冻结运行快照"), right single primary CTA button "开始优化".
