---
name: NTX — Enterprise Data Intelligence
description: Unified Dual-Surface Design System (Public Persuade + Internal Operate) for the NTX Marketing Intelligence Platform
colors:
  obsidian-navy: "#0a1628"
  cobalt-primary: "#1d4ed8"
  cobalt-hover: "#1e40af"
  cobalt-deep: "#172554"
  cobalt-subtle: "#eff6ff"
  signal-teal: "#0f766e"
  signal-teal-hover: "#115e59"
  signal-teal-subtle: "#f0fdfa"
  burnished-amber: "#cf8217"
  burnished-amber-hover: "#b46a0d"
  burnished-amber-deep: "#8c4f08"
  burnished-amber-subtle: "#fef6e7"
  burnished-amber-border: "#edd3a4"
  warm-alabaster: "#fcf9f2"
  ivory-warm: "#f6efe0"
  public-paper-alt: "#faf8f4"
  public-rule: "#e6dfd2"
  slate-canvas: "#f6f8fb"
  crisp-surface: "#ffffff"
  surface-muted: "#f1f4f9"
  border-subtle: "#e3e8ef"
  border-strong: "#c8d2e0"
  ink-primary: "#0b1526"
  ink-secondary: "#334155"
  ink-muted: "#526075"
  sidebar-obsidian: "#0b1324"
  sidebar-text: "#cbd5e1"
  status-success: "#15803d"
  status-success-bg: "#eefbf3"
  status-warning: "#9a4a06"
  status-warning-bg: "#fef7e6"
  status-danger: "#c81e1e"
  status-danger-bg: "#fef2f2"
  chart-blue: "#3b82f6"
  chart-sky: "#38bdf8"
  chart-teal: "#14b8a6"
  chart-amber: "#d97706"
  chart-coral: "#dc2626"
  chart-grid: "#e2e8f0"
  chart-axis: "#475569"
typography:
  display:
    fontFamily: "Inter, system-ui, -apple-system, BlinkMacSystemFont, Segoe UI, sans-serif"
    fontSize: "2.25rem"
    fontWeight: 800
    lineHeight: 1.15
    letterSpacing: "-0.03em"
  headline:
    fontFamily: "Inter, system-ui, -apple-system, BlinkMacSystemFont, Segoe UI, sans-serif"
    fontSize: "1.5rem"
    fontWeight: 700
    lineHeight: 1.28
    letterSpacing: "-0.022em"
  title:
    fontFamily: "Inter, system-ui, -apple-system, BlinkMacSystemFont, Segoe UI, sans-serif"
    fontSize: "1.125rem"
    fontWeight: 700
    lineHeight: 1.35
    letterSpacing: "-0.015em"
  body:
    fontFamily: "Inter, system-ui, -apple-system, BlinkMacSystemFont, Segoe UI, sans-serif"
    fontSize: "0.875rem"
    fontWeight: 400
    lineHeight: 1.6
    letterSpacing: "0em"
  label:
    fontFamily: "Inter, system-ui, -apple-system, BlinkMacSystemFont, Segoe UI, sans-serif"
    fontSize: "0.75rem"
    fontWeight: 600
    lineHeight: 1.4
    letterSpacing: "0.01em"
  mono-metric:
    fontFamily: "JetBrains Mono, ui-monospace, SFMono-Regular, Menlo, Consolas, monospace"
    fontSize: "0.875rem"
    fontWeight: 700
    lineHeight: 1.3
    letterSpacing: "-0.01em"
rounded:
  sm: "8px"
  md: "12px"
  lg: "16px"
  xl: "20px"
  full: "9999px"
spacing:
  space-1: "2px"
  space-2: "4px"
  space-3: "8px"
  space-4: "12px"
  space-5: "16px"
  space-6: "24px"
  space-7: "32px"
  space-8: "48px"
  space-9: "64px"
components:
  button-amber-public:
    backgroundColor: "{colors.burnished-amber}"
    textColor: "{colors.crisp-surface}"
    rounded: "10px"
    padding: "12px 24px"
    height: "46px"
  button-primary-internal:
    backgroundColor: "{colors.cobalt-primary}"
    textColor: "{colors.crisp-surface}"
    rounded: "{rounded.sm}"
    padding: "9px 16px"
  button-danger-internal:
    backgroundColor: "{colors.status-danger}"
    textColor: "{colors.crisp-surface}"
    rounded: "{rounded.sm}"
    padding: "9px 16px"
  card-public:
    backgroundColor: "{colors.crisp-surface}"
    textColor: "{colors.obsidian-navy}"
    rounded: "{rounded.lg}"
    padding: "24px"
  card-internal:
    backgroundColor: "{colors.crisp-surface}"
    textColor: "{colors.ink-primary}"
    rounded: "{rounded.md}"
    padding: "20px"
  input-field:
    backgroundColor: "{colors.crisp-surface}"
    textColor: "{colors.ink-primary}"
    rounded: "{rounded.sm}"
    padding: "10px 12px"
---

# Design System: NTX — Enterprise Data Intelligence

> Canonical token source: [`frontend/src/styles/tokens.css`](frontend/src/styles/tokens.css), [`frontend/src/styles/public.css`](frontend/src/styles/public.css), [`frontend/src/styles/internal.css`](frontend/src/styles/internal.css), and [`frontend/src/index.css`](frontend/src/index.css).

## Overview

**Creative North Star: "Editorial Precision Meets Analytical Calm"**

NTX uses a deliberate **dual-surface architecture** that shares one underlying geometric grammar, typography system, and accessibility standard while calibrating surface warmth, density, and motion to each user's intent:

1. **Public Website (`Persuade` surface — `/`, `/du-an`, `/dich-vu`, `/lien-he`, `/ve-chung-toi`, `/goc-nhin`):** Warm Alabaster and Ivory planes paired with Deep Obsidian Navy ink and Burnished Amber conversion actions. Generous vertical rhythm, empirical case proof, and restrained entrance motion establish institutional credibility without marketing hype.
2. **Internal Business Platform (`Operate` surface — `/internal/*`):** Calm Cool-Slate canvas, crisp white analytical cards, Obsidian Navy navigation rail, Precision Cobalt focus/actions, and Signal Teal verification accents. Designed for multi-hour analyst, sales manager, and admin workflows where scan speed, tabular legibility, and clear evidence boundaries outweigh visual flair.

**Key Characteristics:**
- **Single-brand typographic unity:** Inter across headings, UI controls, and prose, paired with JetBrains Mono (`tabular-nums`) for KPIs, currency, ROAS multipliers, IDs, and forecast metrics.
- **Empirical honesty on every surface:** Public showcase cards and internal ML panels surface real verified metrics (`1.872` rows, `2,42x` ROAS, `K = 4` clusters, `$82–$446/tuần`) instead of fabricated vanity numbers.
- **Strict CSS surface isolation:** Public selectors (`.public-*`, `.home-*`, `.pub-*`, `.ntx-*` in `public.css`) and internal selectors (`.internal-*`, `.mip-*` in `internal.css`) do not bleed across shells.

## Colors

The palette separates **editorial brand warmth** (public conversion) from **analytical precision** (internal operations), keeping all foreground/background text pairs at WCAG AA (`>= 4.5:1`).

### Primary
- **Precision Cobalt** (`--color-primary: #1d4ed8`, hover `#1e40af`, deep `#172554`, subtle `#eff6ff`): Primary actions, active tabs, focus rings (`--color-ring: #2563eb`), and highlighted navigation states inside `/internal/*`.
- **Deep Obsidian Navy** (`--color-navy-deep: #0a1628`, `--color-internal-sidebar: #0b1324`): Primary ink for headings, executive footer band, dark preview cards, login atmosphere, and the persistent internal left navigation rail.

### Secondary
- **Burnished Amber** (`--color-amber: #cf8217`, hover `#b46a0d`, deep `#8c4f08`, subtle `#fef6e7`, border `#edd3a4`): Public primary CTA buttons (`.ntx-btn-amber`), brand highlight accents, numbered workflow indicators, and consultation promise numerals.
- **Signal Teal** (`--color-accent: #0f766e`, hover `#115e59`, subtle `#f0fdfa`): Analytical secondary accent, KAG benchmark highlights, positive confirmation chips, and secondary chart series.

### Neutral
- **Public Paper Plane:** Warm Alabaster (`#fcf9f2`), Warm Ivory (`#f6efe0`), Alabaster Alt (`#faf8f4`), Muted Band (`#f5f1e8`), and warm hairline rules (`--public-rule: #e6dfd2`, `--public-rule-strong: #d5cab7`).
- **Internal Analytical Plane:** Slate Canvas (`--color-background: #f6f8fb`), Crisp White Surface (`--color-surface: #ffffff`), Muted Surface (`#f1f4f9`), Tinted Surface (`#e8eef6`), and crisp slate borders (`--color-border-subtle: #e3e8ef`, `--color-border-strong: #c8d2e0`).
- **Text Hierarchy:** Primary Ink (`#0b1526`), Heading Navy (`#0a1628`), Secondary Slate (`#334155`), and Muted Slate (`#526075`).

### Semantic & Data Visualization
- **Semantic Statuses:** Success (`#15803d` on `#eefbf3`), Warning (`#9a4a06` on `#fef7e6`), Danger (`#c81e1e` on `#fef2f2`), and Info (`#1d4ed8` on `#eff6ff`), each paired with a dedicated 1px border token.
- **Chart Palette (`--chart-series-*`):** Blue (`#3b82f6` / `#1e40af`), Sky (`#38bdf8`), Teal (`#14b8a6` / `#0f766e`), Amber (`#d97706` / `#fbbf24`), Coral (`#dc2626`), Grid Line (`#e2e8f0`), and Axis Text (`#475569`).

### Named Rules
- **The Surface Temperature Rule.** Warm Alabaster and Burnished Amber belong exclusively to the Public Website; Cool Slate and Precision Cobalt govern the Internal Platform. Never mix warm alabaster panels inside internal data tables or bright cobalt CTAs onto warm public hero bands.
- **The Zero-Hex Component Rule.** Feature TSX components reference semantic CSS custom properties (`var(--color-*)`, `var(--chart-series-*)`) and stylesheet classes rather than raw hex literals.

## Typography

**UI & Heading Font:** `"Inter", system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif` (loaded at weights `400`, `500`, `600`, `700`, `800` with `font-feature-settings: "cv02", "cv03", "cv04", "cv11"` for full Vietnamese diacritic legibility and crisp digit disambiguation).

**Data & Metric Font:** `"JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace` with `font-variant-numeric: tabular-nums` for KPI values, currency amounts, ROAS/CPA readouts, table numeric columns, and step indices (`01.`, `02.`, `03.`).

### Hierarchy
- **Display** (`800`, `clamp(1.85rem, 3.1vw, 2.55rem)` public hero / `2.25rem` base, `line-height: 1.15`, `letter-spacing: -0.03em`, Sentence-case, `text-wrap: balance`): Public hero headlines.
- **Headline** (`700–800`, `1.5rem–1.875rem`, `line-height: 1.25–1.3`, `letter-spacing: -0.022em`): Section headers and internal `.page-title`.
- **Title** (`700`, `1.02rem–1.25rem`, `line-height: 1.35`, `letter-spacing: -0.015em`): Card titles, modal headings, and workbench panel headers.
- **Body** (`400`, `0.875rem` internal / `0.95rem–1rem` public, `line-height: 1.6`, `text-wrap: pretty`): Descriptions, recommendations, table cells, and form labels.
- **Label & Micro-Copy** (`600–700`, `0.75rem–0.82rem`, `line-height: 1.4`): Badges, table column headers, breadcrumbs, and helper captions.
- **Mono Metric** (`700`, `JetBrains Mono` / `tabular-nums`): KPI figures (`clamp(1.18rem, 1.42vw, 1.42rem)` public stat bento; `1.35rem–1.75rem` internal KPI cards).

### Named Rules
- **The Sentence-Case Rule.** Use Sentence-case across all Vietnamese public and internal headlines rather than ALL-CAPS display headings, preserving diacritic tone-mark readability at large sizes.

## Layout

- **Shared Container Spine:** `--container-max-width: 1280px`. Public navbar inner rail (`max-width: 1328px; padding: 0 24px`) and executive footer (`max-width: calc(1280px + 48px); padding: 64px 24px 44px`) align flush to the exact `1280px` left and right content edges at `1440px`.
- **Chrome Dimensions:** `--public-header-height: 74px`, `--internal-header-height: 60px`, `--internal-sidebar-width: 256px`.
- **CLS Prevention:** `.public-main` reserves `min-height: 75vh`; `HomePage` is eagerly bundled so `/` renders hero + poster on first frame (`CLS = 0.000`). Internal lazy routes use `.internal-route-loading` (`padding: var(--space-4) 0`) instead of `.public-container` to avoid horizontal padding jumps.
- **ML & What-If Workbench Grid:** `.ntx-wb-layout` uses `minmax(320px, 384px) minmax(0, 1fr)` on desktop and stacks cleanly to 1 column at `<= 1180px` so output charts and evidence tables are never squeezed beside the `256px` sidebar.
- **Observed Breakpoints:** `1180px` (workbench stack), `1120px` (workflow grid 5 -> 3 cols), `1080px` (public hero/split stack), `1024px` (sidebar drawer & footer 4 -> 2 cols), `920px` (mobile public nav), `768px` (tablet single-column bands), `680px` (mobile grids & compact forms), `420px` (full-width CTA buttons).
- **Spacing Rhythm:** Base scale from `2px` (`--space-1`) to `64px` (`--space-9`); unified `20px` gutter across Bento grids and `16px–24px` gaps inside internal analytical panels.

## Elevation & Depth

Depth is conveyed through **subtle hairline borders (`1px solid`) plus layered Obsidian-tinted ambient shadows** (`rgba(10, 22, 40, ...)`), never harsh black drop shadows or decorative neon glows.

### Shadow Vocabulary
- `--shadow-xs`: `0 1px 2px rgba(10, 22, 40, 0.04), 0 1px 1px rgba(10, 22, 40, 0.02)` — flat chips, compact cards, form controls.
- `--shadow-sm`: `0 2px 6px -1px rgba(10, 22, 40, 0.06), 0 1px 2px -1px rgba(10, 22, 40, 0.04)` — primary content cards, KPI cards, table panels.
- `--shadow-md`: `0 12px 28px -8px rgba(10, 22, 40, 0.1), 0 4px 10px -4px rgba(10, 22, 40, 0.05)` — consultation form shell, sticky dropdowns, floating menus.
- `--shadow-card-hover`: `0 16px 32px -12px rgba(10, 22, 40, 0.12), 0 4px 12px -4px rgba(10, 22, 40, 0.05)` — hover state on interactive public bento/project cards.
- `--mip-int-shadow-overlay`: `0 24px 56px -14px rgba(7, 14, 29, 0.28), 0 8px 20px -6px rgba(7, 14, 29, 0.12)` — modals, drawers, and toast notifications over a `rgba(7, 14, 29, 0.5)` frosted backdrop.

### Motion & Reduced Motion
- **Easing:** `--ease-out-expo: cubic-bezier(0.16, 1, 0.3, 1)` for entrance/overlay motion (`240ms–280ms`); `--ease-out-quart: cubic-bezier(0.25, 1, 0.5, 1)` for micro-interactions (`150ms`).
- **Reduced Motion:** `@media (prefers-reduced-motion: reduce)` disables decorative entrance animations (`.ntx-reveal`, `.mip-ui-modal`, `.mip-ui-drawer`, `.mip-ui-toast`, `.ntx-hero-badge-dot`) while preserving slowed skeleton loading cues (`2.8s`) and subtle `120ms` state transitions.

## Shapes

- **Radius Scale:** `--radius-sm: 8px` (inputs, internal buttons, badges), `--radius-md: 12px` (internal panels, modals, dropdowns, service option cards), `--radius-lg: 16px` (public bento cards, project cards, consultation surfaces), `--radius-xl: 20px` (hero poster frames), `--radius-full: 9999px` (pills, status chips, scrollbars).
- **Consistent 4-Sided Hairlines:** Every rounded surface uses an even `1px` perimeter border. One-sided thick accent stripes (`border-left: 4px solid ...` on rounded cards) are avoided.
- **Unified Iconography:** Crisp single-stroke inline SVGs (`strokeWidth="2"`, `strokeLinecap="round"`, `strokeLinejoin="round"`, `aria-hidden="true"` when paired with text) replace raw Unicode glyphs (`✕`, `★`, `→`).

## Components

- **Public Amber CTA (`.ntx-btn-amber`):** Confident primary conversion button; `10px` radius, `min-height: 46px`, `12px 24px` padding, burnished amber vertical sheen with white bold text, crisp lift on hover, `:focus-visible` `2px` cobalt outline + `3px` translucent halo.
- **Internal Action Buttons (`.btn`, `.btn-primary`, `.btn-secondary`, `.mip-ui-btn-danger`):** Quiet operational controls; `8px` radius, Cobalt primary / Crisp White bordered secondary / Crimson gradient danger, disabled state reduced opacity with `cursor: not-allowed`.
- **KPI & Stat Cards (`.ntx-stat-card`, `.kpi-card`):** Clean scannable metric containers; label on top (`0.78rem`, muted), tabular monospace metric in the middle, single concise footnote below.
- **Data Tables (`.mip-ui-table`) & Charts (`.mip-an-svg`):** Sticky subtle header surface (`#f8fafc`), row hover highlight (`#f2f5fa`), keyboard `:focus-visible` ring on clickable rows, horizontal touch scrolling (`-webkit-overflow-scrolling: touch`) with mobile swipe hint at `<= 640px`.
- **Overlays (`Modal.tsx`, `Drawer.tsx`, `Toast.tsx`):** Animated entrance over frosted dark backdrop, `Escape`-key dismissal, unified SVG close icon (`16px × 16px`), accessible `role="dialog"` / `aria-modal="true"`.
- **Navigation (`PublicLayout.tsx`, `InternalLayout.tsx`):** Public sticky frosted navbar (`74px`) with mega-dropdown and mobile collapse at `<= 920px`; Internal fixed dark sidebar (`256px`) with translucent cobalt active pill and frosted topbar (`60px`) showing role identity & route breadcrumbs.

## Do's and Don'ts

### Do:
- **Do** keep every public and internal metric grounded in verified NTX data (`1.872` rows, `2,42x` ROAS, `K = 4` clusters, `$81,64–$446,18/tuần`) and surface plain Vietnamese copy without raw RBAC codes (`iam:*`) or API URLs in user-facing UI.
- **Do** apply `font-family: var(--font-mono)` and `font-variant-numeric: tabular-nums` to all numeric KPIs, currency amounts, ROAS/CPA figures, and numbered list markers (`01.`, `02.`, `03.`).
- **Do** optimize large hero/editorial visuals to WebP with explicit `width` and `height` attributes (`hero-banner-stage.webp` `90.4 KiB`, `project-banner-stage.webp` `110.8 KiB`) and keep `HomePage` eagerly loaded for `0.000` CLS.
- **Do** use semantic CSS variables (`var(--color-*)`, `var(--chart-series-*)`) and scoped stylesheets (`public.css` vs `internal.css`) for all visual styling.

### Don't:
- **Don't** place one-sided thick accent borders (`border-left: 3px/4px`) on rounded cards, toasts, or evidence layers.
- **Don't** use ALL-CAPS for multi-word Vietnamese hero headlines or decorative eyebrow labels stacked redundantly above section titles.
- **Don't** use raw Unicode glyphs (`✕`, `★`, `→`) as interactive close icons, rating markers, or primary button arrows.
- **Don't** wrap `/internal/*` routes in `.public-container` suspense fallbacks or squeeze 2-column ML/What-If workbenches below `1180px` when the internal sidebar is expanded.
