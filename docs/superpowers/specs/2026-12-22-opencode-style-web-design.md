# OpenCode-style web redesign

Date: 2026-12-22
Status: approved (user chose the OpenCode palette)

## Goal

Restyle the whole DEXTER web interface (the Cloudflare Worker page and the
embedded control panel) after OpenCode, and compact the layout. Only CSS and
page markup change; backend, APIs, ids, labels and behaviour stay as they are.

## Design tokens

Taken from the OpenCode `opencode` theme:

| token | dark | light |
| --- | --- | --- |
| background | `#0a0a0a` | `#ffffff` |
| sidebar | `#0f0f0f` | `#FFF7F1` |
| panel / card | `#141414` | `#FFF7F1` |
| element / control | `#1e1e1e` | `#f5f0eb` |
| border | `#282828` | `#ebe4db` |
| strong border | `#3c3c3c` | `#d4d4d4` |
| text | `#eeeeee` | `#1a1a1a` |
| muted | `#8a8a8a` | `#6b6b6b` |
| primary | `#EC5B2B` | `#c94d24` (text accent), `#EC5B2B` (fills) |
| green | `#8ec07c` | `#2e7d46` |
| warning | `#e5c07b` | `#9a6b12` |
| danger | `#e06c75` | `#d1383d` |

Look: monospace-first labels, headings, nav, buttons, badges and numbers
(`Cascadia Mono`, `Consolas`, monospace); Segoe UI only for prose. Borders are
1px, radii 2-3px, no drop shadows, no gradients except the existing day/night
toggle animation.

## Worker page (`cloudflare/dashboard.mjs`)

- Sidebar 218px: small brand logo, uppercase mono nav with CSS-counter numbers
  `01..06`, compact 32px links, active item = `#1e1e1e` fill plus 2px orange
  left edge. Side footer compact.
- Top bar 44px: crumb + scaled-down sky toggle (all `u447-*` animation and
  view-transition rules kept) + "WEB ONLINE" indicator.
- Page header: small eyebrow, 20px mono title without the decorative `_`,
  one-line 12.5px description.
- Overview: 3 metric tiles -> 5 shortcut tiles (one row) -> "Kết nối backend"
  refresh strip. The duplicate "Quản lý backend" panel is removed.
- Operations centre: full-width hero and metrics, then two-column rows:
  "Thêm backend" | "Danh sách backend", "Tài nguyên backend" | "Truy cập
  nhanh", "Ubuntu VPS" | "Hướng dẫn sử dụng".
- Settings: two panels side by side above the embedded panel frame, reduced to
  260px on desktop (360px on phones) to fit the API form without a tall gap.
- Terminal, help dialog, toasts, footer restyled with the same tokens.
- Embedded frame fills the remaining viewport height on Manager/Forward
  (`calc(100vh - 170px)`), so the page itself never scrolls vertically.

## Panel (`login/control/DEXTER-SESSION.html`)

- Same palette; `:root` is 13px (down from 16px), inputs 13px / ~32px high,
  buttons 12px mono, radii 2-3px.
- Account rows: 32px avatar, 8px/10px padding, 164px fixed state column,
  27px action buttons; the fixed grid tracks and all `data-view` rules stay.
- FORWARD blocks, progress rows, tiles, dialogs, proxy/import lists compacted
  with the same tokens.

## Preserved contracts

- All element ids, class names used by scripts, hidden attributes and
  Vietnamese copy (including "Web online", "Tải DEXTER cho Windows" twice,
  `forward` page title/description strings in the Worker script).
- `cloudflare/dashboard.mjs` INIT and UI strings are untouched.
- Raw HTML fragments asserted by `cloudflare/worker.test.mjs`:
  `<section class="workspace-page" data-page="forward" hidden></section>`,
  nav `<a ...><svg class="dex-icon"` adjacency, five overview-actions links,
  `#vps-guide` between the support and settings pages, both download anchors.
- `tests/check_layout.py`: row columns aligned, first `section.panel` is the
  account list at >90% of frame, every page >70% of the viewport, `#forwardPage`
  >90% of frame.
