# BioPay HR — Design System (`DESIGN.md`)

A fast, zero-bloat biometric attendance & payroll interface built on crisp ledger typography, living time-of-day sky feedback, and strict Web Interface Guidelines compliance.

---

## 1. Visual Direction & Palette

| Token | Value | Role |
| :--- | :--- | :--- |
| `--bg` | `#f7f7f5` | Warm Stone canvas (low eye fatigue, clear hierarchy) |
| `--card` | `#ffffff` | Surface cards & tables with `1px solid #e6e5e0` hairline border |
| `--navy` | `#111315` | Obsidian navigation rail & login showcase |
| `--blue` (Primary Accent) | `#0f766e` | Deep Emerald Teal for primary actions, active nav, focus rings |
| `--blue-d` | `#0b5e58` | Primary hover / pressed state |
| `--text` | `#14171a` | High-contrast ink |
| `--muted` | `#646a73` | Secondary labels & metadata |
| `--green` / `--orange` / `--red` | `#15803d` / `#b45309` / `#b91c1c` | Semantic status dots & alerts |

- **No generic SaaS boilerplate:** No heavy drop shadows (`--shadow` stays hairline `0 1px 2px rgba(17,19,21,.04)`), no rainbow tutorial cards, no loud pastel pills (outlined dot badges only).
- **Radius:** Sharp, deliberate `8px` controls (`btn`, `input`) and `10px–12px` containers (`card`, `sky-hero`, `dialog`).

---

## 2. Typography & Numbers

- **Font:** Local `Inter` variable font (`font-display: swap`).
- **Headings (`h1`, `h2`, `h3`):** Tight negative tracking (`-0.02em`), `text-wrap: balance`, `scroll-margin-top: 72px`.
- **Tabular Figures:** `font-variant-numeric: tabular-nums` enforced on KPI counters, hours, and currency columns.
- **Copy Punctuation:** Typographic ellipsis `…` (`Checking location…`), concise active-voice action labels.

---

## 3. Living Sky Punch Hero (Time-of-Day System)

Located exclusively inside the Employee Home hero (`me/home.html`) so tabular attendance & payroll data remain spotless and legible:

| Local Time Window | Class | Atmosphere & Celestial Motion |
| :--- | :--- | :--- |
| `05:00 – 11:59` | `sky-morning` | Warm dawn horizon gradient (`#fffcf5 → #fde68a`); sun rises smoothly above the horizon arc |
| `12:00 – 16:59` | `sky-afternoon` | Bright daylight sky (`#f8fcff → #bae6fd`); sun rests high at zenith |
| `17:00 – 19:59` | `sky-evening` | Golden sunset horizon (`#fff8f3 → #fecaca`); sun descends warmly toward horizon |
| `20:00 – 04:59` | `sky-night` | Calm slate-indigo night (`#111827 → #283548`); crescent moon & subtle static stars |

- **When Clocked In (`is-punched`):** Subtle concentric solar/lunar halo ring highlights active shift without any continuous CPU animation loop.
- **Performance Guarantee:** Zero external GIFs/videos/heavy JS libraries (`< 2 KB` inline SVG + CSS), compositor-only `transform` and `opacity` transitions, respects `@media (prefers-reduced-motion: reduce)`.

---

## 4. Mobile-First Ergonomics

- **Bottom Tab Bar (`.mob-nav`):** Fixed 4-tab employee navigation (`Home | Attendance | Leaves | Payslips`) below `900px` with `env(safe-area-inset-bottom)`.
- **2×2 KPI Icon Tiles (`.kpi-grid`):** Compact touchable icon cards replacing tall vertical stacks on mobile.
- **Punch Card Focus:** Hides verbose shift/geofence metadata below `560px`, presenting the Living Sky + full-width Punch In / Out CTA button; out-of-range attempts open an immediate accessible `<dialog>`.
- **One-Glance Tables (`.att-tbl`, `.lv-tbl`):** Transform wide multi-column tables into zero-horizontal-scroll card rows on mobile.

---

## 5. Web Interface Guidelines Compliance

- `touch-action: manipulation` across interactive elements; `overscroll-behavior: contain` in `<dialog>` and mobile drawer.
- `:focus-visible` ring preserved on all controls; skip-to-content link included; decorative icons marked `aria-hidden="true"`.
- SVG `<g>` transforms scoped with `transform-box: fill-box; transform-origin: center`.
- Brand identifiers wrapped with `translate="no"`; codes/usernames/emails set `spellcheck="false"`.
