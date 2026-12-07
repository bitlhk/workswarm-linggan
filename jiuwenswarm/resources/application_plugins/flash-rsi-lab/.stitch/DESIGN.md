---
name: FinRSI Minimalist Sci-Tech Precision
colors:
  background: '#f7fafe'
  on-background: '#0f172a'
  surface: '#f7fafe'
  surface-bright: '#ffffff'
  surface-dim: '#e8eef7'
  surface-container-lowest: '#ffffff'
  surface-container-low: '#f1f4f8'
  surface-container: '#eef3fa'
  surface-container-high: '#e5e8ec'
  surface-container-highest: '#e0e3e7'
  on-surface: '#181c1f'
  on-surface-variant: '#334155'
  outline: '#64748b'
  outline-variant: '#d7e2f0'
  surface-tint: '#2151da'
  primary: '#0037b0'
  on-primary: '#ffffff'
  primary-container: '#1d4ed8'
  on-primary-container: '#cad3ff'
  secondary: '#006a63'
  on-secondary: '#ffffff'
  secondary-container: '#99efe5'
  on-secondary-container: '#006f67'
  tertiary: '#733100'
  on-tertiary: '#ffffff'
  tertiary-container: '#984300'
  on-tertiary-container: '#ffcaae'
  error: '#dc2626'
  on-error: '#ffffff'
  error-container: '#ffdad6'
  on-error-container: '#93000a'
typography:
  display-md:
    fontFamily: Plus Jakarta Sans
    fontSize: 24px
    fontWeight: '700'
    lineHeight: 32px
    letterSpacing: -0.02em
  headline-sm:
    fontFamily: Plus Jakarta Sans
    fontSize: 18px
    fontWeight: '700'
    lineHeight: 26px
    letterSpacing: -0.01em
  title-md:
    fontFamily: Plus Jakarta Sans
    fontSize: 15px
    fontWeight: '600'
    lineHeight: 22px
    letterSpacing: '0'
  body-md:
    fontFamily: Plus Jakarta Sans
    fontSize: 14px
    fontWeight: '400'
    lineHeight: 22px
    letterSpacing: '0'
  label-sm:
    fontFamily: Plus Jakarta Sans
    fontSize: 12px
    fontWeight: '600'
    lineHeight: 16px
    letterSpacing: 0.01em
  mono-metric:
    fontFamily: JetBrains Mono
    fontSize: 22px
    fontWeight: '700'
    lineHeight: 28px
    letterSpacing: -0.02em
rounded:
  sm: 6px
  DEFAULT: 8px
  md: 12px
  lg: 16px
  full: 9999px
spacing:
  unit: 4px
  xs: 4px
  sm: 8px
  md: 16px
  lg: 24px
  xl: 32px
  gutter: 16px
  margin-desktop: 24px
---

# Design System: FinRSI · 金融Harness自进化 v2.0（简约科技感）
**Project ID:** `2057902230030931121`
**Stitch Canvas:** https://stitch.withgoogle.com/projects/2057902230030931121
**Design System Asset:** `assets/f2c533eb8f234928bbe854d7dd3e3978`

## 1. Visual Theme & Atmosphere
FinRSI adopts a **Minimalist Sci-Tech Precision** aesthetic tailored for institutional and retail bank relationship managers operating inside WorkSwarm. The light workspace uses an airy Cool Alabaster Frost canvas (`#f5f8fc` / `#f7fafe`) etched with a subtle `24px` micro-dot architectural grid (`#d7e2f0`), paired with elevated Pure Crisp White cards (`#ffffff`) bounded by `1px` precision hairlines and whisper-soft ambient depth (`0 4px 16px rgba(15, 23, 42, 0.04)`).

Rather than relying on decorative neon glows, thick colored edge bars, or multi-layered colored boxes, visual authority comes from generous whitespace, strict tabular numeric alignment, crisp `1.5px`-stroke vector iconography, and purposeful live telemetry (subtle sonar pulse indicators and smooth Bezier lineage curves). A calibrated Deep Space OLED dark mode (`#060b17` canvas with `#0e1526` frosted slate surfaces and `#2563eb` WCAG-AA primary cobalt) mirrors the exact same restrained geometry and contrast discipline.

## 2. Color Palette & Roles
Every foreground/background and CTA pair enforces WCAG 2.1 AA contrast ($\ge 4.5:1$):
- **Primary Foundation (Light):**
  - **Cool Alabaster Frost** (`#f7fafe` / `#f5f8fc`) — Root canvas with subtle `24px` micro-dot grid.
  - **Pure Crisp White** (`#ffffff`) — Primary elevated cards, workspace headers, and modals.
  - **Frost Telemetry Panel** (`#eef3fa`) & **Soft Slate Fill** (`#f1f4f8`) — Inset summary strips, table headers, and secondary controls.
  - **Slate Hairline** (`#d7e2f0`) & **Control Slate** (`#64748b`) — Crisp `1px` card hairlines and interactive input borders.
- **Accent & Interactive:**
  - **Institutional Electric Cobalt** (`#1d4ed8` primary container / `#0037b0` primary ink on `#ffffff`, $\ge 6.70:1$) — Sole brand accent for primary CTAs (`发起新优化`, `开始优化`, `确认升级助手`), active navigation underlines, active stage tabs, and `2px` `:focus-visible` rings.
  - **Ice Cobalt Tint** (`#e8f1ff` / `#dce1ff` with `#1e3a8a` / `#0039b5` ink) — Active selection chips, bound model badges, and evolution highlights.
  - **Cyber Teal** (`#006a63` / `#0f766e` on `#ffffff`, `#00504a` on `#99efe5`) — Verified live telemetry indicators and active status signals.
- **Typography & Ink Hierarchy:**
  - **Obsidian Ink** (`#0f172a` / `#181c1f`) — Headlines, primary table titles, and tabular scores.
  - **Graphite** (`#334155`) — Body prose, business takeaways, and scoring explanations.
  - **Steel Muted** (`#475569`) — Secondary timestamps and metadata captions (never below `4.5:1`).
- **Functional States:**
  - **Emerald Success** (`#065f46` ink on `#ecfdf5`) — Verified passes, score gains (`+7`), and active local plugin badges.
  - **Amber Caution** (`#92400e` ink on `#fffbeb`) — Pending publish state (`待确认发布` / `当前仍为优化前原版`) and baseline gap callouts.
  - **Crimson Redline Veto** (`#991b1b` ink on `#fef2f2` / `#ffdad6`) — Compliance redline vetoes and destructive rollback actions.
- **OLED Dark Mode Counterpart:**
  - `#060b17` deep-space canvas (`radial-gradient` micro-dot grid in `#1e293b`), `#0e1526` frosted cards, `#f8fafc` / `#cbd5e1` / `#94a3b8` inks, `#2563eb` primary CTA (`5.17:1` with white text), and full-contrast dashed/tinted borders on non-selected evolution nodes (never `opacity: 0.54`).

## 3. Typography Rules
- **UI & Chinese Copy:** `Plus Jakarta Sans` paired with `PingFang SC` / `Microsoft YaHei` for sharp Chinese glyph legibility, tight headline tracking (`-0.02em`), and comfortable `1.57` body line-height (`14px / 22px`).
- **Metrics, Scores & Timestamps:** `JetBrains Mono` with mandatory `font-variant-numeric: tabular-nums` on every score (`86 → 93`), delta (`+7`), percentage (`占 35%`), duration (`03:42`), and timeline timestamp (`14:22:18`).
- **Minimum Size Floor:** Strict `12px` minimum font floor across all labels, dimension chips, and captions (zero `11px` micro-text). `Inter` and serif typefaces are banned.

## 4. Component Stylings
- **Sticky Navigation Bar (`62px`):** Frosted glass bar with the animated **BC-2 Aurora Logo** (`34px × 34px` circular optical disc + `-7px` breathing halo), `FinRSI | 金融Harness自进化`, 3 single-line nav items (`概览`, `发起新优化`, `实验记录`), and a right-aligned theme toggle button (`切换深色外观`).
- **Brand Mark & Animated Sci-Tech Logo (BC-2 Aurora):**
  - **Layer 1 — Breathing Aurora Corona (`.fin-corona`):** Soft blurred (`4px`, `-7px` inset so outer glow never clips the `62px` topbar) conic cobalt-blue (`#3b82f6`), indigo (`#6366f1`), cyan (`#38bdf8`), and warm gold (`#f59e0b`) halo orbiting slowly (`11.5s linear infinite`, subtle scale `0.95 ↔ 1.07`).
  - **Layer 2 — Counter-Rotating Micro-Rays (`.fin-rays`):** Masked repeating-conic radial light beams rotating in reverse (`19s linear infinite`) with soft opacity flutter (`3.2s ease-in-out`).
  - **Layer 3 — Metallic Blue-Gold Rim & 4 Starlight Sparks (`.fin-rim-gold`, `.fin-sparks`):** Crisp rotating conic rim (`8.5s reverse`) paired with 4 twinkling perimeter micro-sparks (`2.2s–3.0s` staggered cycles).
  - **Layer 4 — Frosted Optical Disc & BC-2 Glyph (`.fin-disc`, `.fin-glyph`):** Radial frosted glass medallion (light: `#ffffff → #f4f7fe → #e2e9f8`; dark OLED: `#1e2d4f → #0f172a → #090e1c`) housing a geometric cobalt `F` (`#1d4ed8 → #2563eb`) whose middle arm sweeps seamlessly into an ascending cyan-to-gold zigzag trajectory arrow (`#0ea5e9 → #38bdf8 → #f59e0b`) with subtle vertical float (`3.0s`) and a beating golden apex starlight node (`2.2s`).
- **Buttons:** Flat tactile surfaces (`8px` radius, `36px`–`44px` height) with `2px` cobalt `:focus-visible` outline and zero outer neon glow.
- **Cards & Containers:** Single-layer `1px solid` hairline (`#d7e2f0`), `12px`–`16px` radius, whisper-soft shadow. Maximum 2 levels of card nesting; zero thick top/left accent stripes or corner HUD brackets.
- **Selects & Run Switchers:** Native or custom dropdowns reserve `28px` right padding with `text-overflow: ellipsis` so long Chinese experiment titles never touch the chevron icon.
- **Data Tables & Score Comparison:** Generous cell padding; the primary CJK dimension column enforces `min-width: 180px` so 10-character Chinese names (`产品对比框架与逻辑完整`) render cleanly on one single line.
- **Status Pills & Chips:** Pill-shaped (`9999px`) indicators pairing `1.5px`-stroke vector SVG icons with high-contrast text (strictly zero emojis).

## 5. Layout Principles & Motion
- **Fluid Container & Staging:** `1320px` max-width centered layout using CSS Grid. Experiment details are cleanly separated into a unified workspace header with a 3-stage tab bar (`1. 运行过程` › `2. 结论与差异` › `3. 升级与发布`), keeping live telemetry, executive diff + evolution tree, and calm release confirmation strictly scoped to their respective tabs.
- **Purposeful Motion:** GPU-only `transform`/`opacity` micro-interactions (BC-2 4-layer aurora logo choreography, sonar telemetry pulse, smooth progress shimmer, Bezier lineage focus highlighting) with strict `@media (prefers-reduced-motion: reduce)` compliance across ALL CSS keyframes (including `.fin-aurora-c` logo layers) and SVG SMIL animations, pausing infinite loops cleanly into a crisp static cobalt-gold aurora disc.

## 6. Anti-Patterns (Banned)
- Zero emojis in any button, chip, status note, or heading.
- Zero purple/neon outer glow shadows or 3+ nested colored wrapper boxes.
- Zero `opacity < 0.85` dimming on readable text cards (especially non-selected evolution graph nodes).
- Zero duplicated prompts, duplicated status banners, or exposed developer jargon (`manifest.json`, `SKILL.md`, `run_id`) in primary business views.
