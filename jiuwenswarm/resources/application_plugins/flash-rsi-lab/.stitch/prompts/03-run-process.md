A live minimalist sci-tech telemetry workspace showing real-time progress of a running FinRSI optimization experiment (Tab 1: 运行过程).

**DESIGN SYSTEM (REQUIRED):**
- Platform: Web, Desktop-first (1320px fluid container)
- Theme: Light Minimalist Sci-Tech Precision
- Background: Cool Alabaster Frost (#f5f8fc) with subtle micro-dot grid
- Surface: Pure Crisp White (#ffffff) elevated cards with 1px Slate Hairline (#d7e2f0)
- Primary Accent: Institutional Electric Cobalt (#1d4ed8) for active tab and active telemetry step
- Secondary Accent: Cyber Teal (#0f766e) for active sonar pulse indicators
- Text Primary: Obsidian Ink (#0f172a); Text Secondary: Graphite (#334155)
- Typography: Plus Jakarta Sans + PingFang SC, JetBrains Mono tabular-nums for live percentages, durations, and timestamps
- Icons: Vector SVG icons only (zero emojis)

**Page Structure:**
1. **Sticky Navigation Bar:** Same FinRSI geometric logo, "概览", "发起新优化", "实验记录", and "切换深色外观".
2. **Unified Run Workspace Shell Header Card:**
   - Top row left: "← 返回实验列表" ghost button, active blue telemetry pill with sonar dot "优化运行中 · 刚刚活跃", concise title "林云岚回访话术与持仓核实 · 客户经理助手", and metadata line "助手：客户经理助手 · 2 轮连续对话 · 4 项分类指标 (100分) · 模型：deepseek-v4.1-flash".
   - Top row right: Generously padded quick experiment switcher dropdown ("林云岚回访话术与持仓核实 · 运行中") with clear spacing before the chevron arrow.
   - Bottom row: 3-stage segmented tab bar: "1. 运行过程" (active primary cobalt pill) › "2. 结论与差异" › "3. 升级与发布".
3. **Overall Stage Telemetry Card:**
   - Header: "自动演进实时进度" on left, "第 1 轮探索中 · 已耗时 03:42" tabular badge and subtle rose outline "停止实验" button on right.
   - Crisp horizontal progress bar at 68% with subtle active shimmer.
   - 4-node horizontal connected pipeline with smooth connector lines:
     1) "冻结原始基线 (86分)" (green completed check)
     2) "诊断失分根因" (green completed check)
     3) "三路并行探索" (active cobalt orbital indicator)
     4) "裁判核验选优" (pending muted circle)
4. **3-Column Parallel Strategy Exploration Grid:** Three balanced crisp cards showing live concurrent routes:
   - Card 1: "路线 1 · 精准修补弱项" | green pill "已完成评分 · 89 分 (+3)" | micro-steps: "生成改法 ✓", "试跑对话 ✓", "裁判打分 ✓" | status note "已补齐产品对比骨架，正在等待同轮对比".
   - Card 2: "路线 2 · 参考高分规律跃迁" | active cobalt pill "裁判核验中" | micro-steps: "生成改法 ✓", "试跑对话 ✓", "裁判打分 ●" | status note "正在逐项核对第 2 轮回访话术合规边界".
   - Card 3: "路线 3 · 精准策展与精简优化" | active cobalt pill "试跑第 2 轮对话" | micro-steps: "生成改法 ✓", "试跑对话 ●", "裁判打分 ○" | status note "正在模拟客户对风险提示的追问响应".
5. **Live Activity Timeline Card:** Chronological feed of the last 5 plain-language milestones with JetBrains Mono timestamps ("14:22:18", "14:21:40", etc.) and crisp status dots. Zero duplicated evolution graph or raw R&D debug dump on this tab.
