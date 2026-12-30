# Forward reports and local system log — design

**Date:** 2026-12-29
**Status:** approved by the user in conversation (chosen 1A and 2A)

## Intent

Two complaints after the multi-account forward release:

1. Forward reports mix cluster and session state. The cluster card carries the
   first session's reason and countdown, a fraction like `195/4847 nhóm`, and a
   stray top-of-page line `Bỏ qua username:...`. While some accounts send and
   others wait on Telegram, the chip says only "chờ Telegram". The detail dialog
   flattens every session's rows together.
2. "Nhật ký hệ thống" on the web dashboard is a browser-only, in-memory list of
   device connection changes. Reloading loses it, and nothing from DEXTER itself
   (forward start/stop, FloodWait, account health, login, proxy checks) appears.

The user chose **1A** for reports — a clean cluster overview separated from
per-session detail — and **2A** for the log — real events written by the local
backend into SQLite, read by the web page.

## Goals

- Cluster card reports only cluster-wide facts: state counts, totals sent /
  skipped, percent bar, actions. No single-session reason, countdown or
  `sent/total` fraction on the card.
- Detail dialog lists the accounts of the cluster (slot, own counts, state,
  countdown, reason, Dừng / Bắt đầu). Selecting an account shows only that
  account's group rows for the current round with a state filter
  (Đã gửi / Bỏ qua / Chờ gửi), each reason on one line with the full text in
  the tooltip.
- FloodWait reason text is built from the live remaining `next_in`:
  `Telegram yêu cầu đợi <span>. Cụm tự chạy tiếp khi hết đợi.`, so the text
  and the countdown the user sees never disagree.
- No routine per-group skip notice in the top bar (`teleNote`); forwards start
  cleanly and the top bar stays quiet while a round runs.
- Backend keeps a persistent `system_log` table (last ~1000 rows) with events
  for forward start/stop/remove/clear, FloodWait hold and auto-resume, session
  halt with reason, round completion with sent/skipped counts, network retry,
  health checks, proxy check finish, login/import/configure/forget actions.
  Messages carry no tokens, secrets or group links; no per-group skip lines.
- Web "Nhật ký hệ thống" reads `GET http://127.0.0.1:18769/desktop/logs`
  when opened and on explicit refresh (no automatic polling), filters by area,
  exports TXT and clears via `POST /desktop/logs/clear` with the existing
  confirm dialog. When the desktop app is not running on this machine it says
  so in Vietnamese instead of showing stale browser events.

## Non-goals

- No cloud sync of logs; logs live only on the machine running DEXTER.exe, like
  the embedded panel.
- No change to forward send semantics, join order, FloodWait hold behaviour
  (still in-memory, lost on restart), reasons, or the `POST /forward` verbs.
- No new "resume" verb; Bắt đầu still rebuilds a fresh round.
- No edit to `UI` or `INIT` of `cloudflare/dashboard.mjs`, and none of the
  removed ids `#importModal`, `#proxyModal`, `#proxyClose`, `#importClose`.
- No sponsored suggestions.

## Approaches considered

### Forward reports

- **A. Cluster aggregate + per-session detail (chosen).** `forward_cluster`
  returns counts, totals, percent and `sessions[]`; no top-level `hold`,
  `reason`, `next_in`, head `slot`/`round` or concatenated `items`. The card
  renders cluster facts; the dialog shows accounts and one selected account's
  rows. Matches how the job actually behaves.
- **B. Keep the mixed payload and filter in the UI.** Fastest, but every client
  keeps guessing which session a `reason` belongs to, and the API keeps lying
  about a cluster-wide hold.
- **C. Split into two endpoints (`/forward/cluster`, `/forward/session`).**
  Cleaner on paper, but the panel polls one `/status` snapshot; an extra
  round-trip and cache layer buy nothing for 5–40 sessions.

### System log

- **A. Backend SQLite table + tokenless loopback read endpoint + separate
  script in `PAGE` (chosen).** Persists across reload and restart, survives the
  web page being closed, and keeps `UI`/`INIT` untouched (CSP stays
  `script-src 'self'`).
- **B. Browser `localStorage` fed by the embedded panel.** No backend work, but
  only captures what the panel happened to see while open, is per-browser, and
  cannot record app start, proxy checks or health sweeps.
- **C. File log (`%LOCALAPPDATA%\DexterLogin\logs`).** Easy to append, but
  trimming, filtering, JSON responses and clearing need a text parser; SQLite is
  already open and gives ids and ordering for free.

## Design

### Cluster view (`backend.py::forward_cluster`)

Per cluster return:

```
{id, link, created, session_count,
 done, pending, skipped, total, percent,
 sending, holding, paused, running, phase,
 sessions: [session view...]}
```

- `done` = sent rows across sessions, `skipped`, `pending`, `total` = sum of
  each session's `total`; `percent` = `round(100*done/total)` (0 when total 0).
- `sending`/`holding`/`paused` count sessions in that state (sending includes
  any session with `running` and no hold; holding = `hold` set; paused =
  stopped/not running with progress kept).
- `phase`: `running` when any session runs, `paused` when any session has a
  round with progress and none runs, else `ready`.
- No top-level `hold`, `reason`, `next_in`, `slot`, `round`, `items`.

`forward_status` keeps `saved`, `clusters`, `cluster` (id of the active edit
target if any, as today) but drops the copied first-cluster `hold`/`reason`/
`next_in`/`items`/`done`/`pending`/`skipped`/`total` top-level keys; `count` is
the number of sessions in the focused cluster when one is selected, else the
number of clusters — tests assert the new shape explicitly.

The panel reads everything from `clusters[i].sessions[j]`; the old top-level
fields are never read.

### Session view and live FloodWait reason

`_forward_session_view` returns the stored session fields plus:

- `next_in`: live seconds remaining from `hold_until` (0 when not holding).
- `reason`: when holding, `Telegram yêu cầu đợi _forward_span(next_in). Cụm tự
  chạy tiếp khi hết đợi.` computed **now** from `next_in`; otherwise the stored
  reason (halt reason or empty). The stored reason is no longer used to hold a
  frozen initial span.
- `state`: `sending`, `holding`, `paused`, `done`, `ready` (existing `phase`
  plus `running`/`hold`/progress).

`_forward_hold` keeps `hold`, `hold_until` and `reason` for persistence, but
the view overrides the text while the hold is active. `_forward_wait` still
ticks `next_in`; the text moves with it.

### UI — cluster card and detail dialog

- Chip per card: `running` (any session sending) → "đang gửi"; else holding →
  "chờ Telegram"; else paused → "tạm dừng"; else done → "hoàn tất"; else
  "sẵn sàng". Never "chờ Telegram" while a sibling is sending.
- Card body: title `Cụm #<id> · <n> tài khoản`, post link, the cluster summary
  line `<K> phiên đang gửi · <N> chờ Telegram · <M> tạm dừng`, totals line
  `Đã gửi <done> · Bỏ qua <skipped>`, percent bar, and actions Bắt đầu/Dừng
  (cluster-level, existing endpoints), Sửa, Xoá. No reason, no countdown, no
  `done/total` fraction on the card.
- Detail dialog (`Mở`/clicking the card): header totals + percent; an account
  table with slot, sent/skipped/total, state chip, live countdown, one-line
  reason (title = full text), Dừng/Bắt đầu. Selecting a row (default: first
  holding else first sending else first) fills the group table below with that
  session's `items` and a state filter `<select>` (Tất cả / Đã gửi / Bỏ qua /
  Chờ gửi). The list scrolls inside the dialog body; footer stays reachable.
- Live countdown: the panel shows `forwardClock(next_in)` and the server's
  `reason` from the same 1.5 s snapshot, so the span in the reason and the
  countdown always come from the same `next_in`. No client-side arithmetic.
- Top bar: `_forward_skip`, forward retry/connect/send notices stop writing
  `self.notice_tab="forward"`; those details belong to the rows/session reason.
  Non-forward notices (login, proxy, import) keep working.
- Edit form loads its group list from the selected cluster's session `items`
  for the first session (all sessions of a cluster share the saved list).

### System log storage (`backend.py`)

- Table in `accounts.sqlite`:
  `system_log(id INTEGER PRIMARY KEY AUTOINCREMENT, at INTEGER NOT NULL, level
  TEXT NOT NULL DEFAULT 'info', area TEXT NOT NULL DEFAULT 'system', message
  TEXT NOT NULL DEFAULT '')`, index on `(id)` implicit, trim after insert to the
  newest `LOG_LIMIT = 1000` rows (`DELETE FROM system_log WHERE id <= (SELECT
  id FROM system_log ORDER BY id DESC LIMIT 1 OFFSET 1000)`).
- `log_event(area, message, level="info")`:
  - `area` in `forward`, `account`, `proxy`, `system`; `level` in `info`,
    `warn`, `error`.
  - Strips URLs (`https?://`, `t.me/…`), collapses whitespace, truncates to 300
    chars; never called with tokens, phone numbers, session strings or group
    links. Group rows are referenced by count only, not by link or username.
  - Failures of the log write itself must not break the caller (wrapped; a
    failed write is swallowed and never raised).
- `system_logs(limit=300, area="")` returns newest-first `{id, at, level,
  area, message}` (`at` as epoch seconds); `clear_logs()` deletes all rows and
  writes one `system` event "Đã xoá nhật ký hệ thống." so the clear is auditable.
- Events recorded:
  - app start (`system`: "DEXTER khởi động, phiên bản <VERSION>.");
  - forward cluster start/stop/remove/clear-reseed, session start, stop, halt
    (`error`, with the Vietnamese halt reason), FloodWait hold start (`warn`,
    slot + span), FloodWait auto-resume (`info`, slot), network retry (`warn`,
    slot + attempt), round cycle completion (`info`, slot + sent + skipped
    counts captured before `forward_cycle` replaces rows), pass finished with
    no group accepted (`warn`, slot);
  - bulk ops: health check / connect / check start and finish with counts
    (`account` or `system`);
  - proxy check finish with alive/dead counts (`proxy`);
  - login/import/configure/forget: one line each (`account`), e.g. "Đã thêm tài
    khoản vào slot N.", "Đã đăng nhập slot N.", "Đã xoá phiên slot N."; no
    phone/username.
- No per-group send/skip/join lines.

### Local API (`server.py`)

New tokenless CORS routes, only for `Origin == WEB_ORIGIN` (same gate as
`/desktop/ready`), placed before the same-origin/token check:

- `GET /desktop/logs?area=<area>&limit=<n>` → `200 {"events":[...],
  "areas":["forward","account","proxy","system"]}`.
- `POST /desktop/logs/clear` with JSON content type and origin `WEB_ORIGIN` →
  `200 {"ok": true, "events": [...]}` where `events` already holds the fresh
  `system` clear audit line (the page reloads the list after clearing).
- `OPTIONS` on both → `204` with `Access-Control-Allow-Origin: <WEB_ORIGIN>`,
  `Vary: Origin`, `Access-Control-Allow-Methods: GET, POST, OPTIONS`,
  `Access-Control-Allow-Headers: Content-Type`,
  `Access-Control-Allow-Private-Network: true`.
- Other origins get `403`; the Host check and `Cross-Origin-Resource-Policy`
  handling are unchanged.

### Web "Nhật ký hệ thống"

- `cloudflare/systemlog.mjs` exports the classic script string; `worker.mjs`
  serves it at `/system-log.js` (GET only, same cache headers as `/app.js`).
  CSP stays `script-src 'self'`.
- `PAGE` terminal section: keep `#eventLog`, `#exportLogs`, `#clearLogs`; add
  `<select id="logArea">` (Tất cả khu vực / Chuyển tiếp / Tài khoản / Proxy /
  Hệ thống), `<button id="refreshLogs">Làm mới</button>` and
  `<span id="logNote">`. Add `<script defer src="/system-log.js"></script>`
  after `/app.js`. New CSS in `CSS` for row grid (time, level, area, message),
  level colors, offline note.
- Script: neuters `appendEvent`/`renderLogs` from `UI` (replace with server
  render, keep `logs` untouched), clones `#exportLogs`, `#clearLogs` and
  `#refreshLogs` to drop old listeners. The user chose no automatic refresh:
  there is no polling timer; it reads `http://127.0.0.1:18769/desktop/logs`
  when the terminal page opens (initial load or `hashchange` into
  `[data-page="terminal"]`), when `#logArea` changes, when "Làm mới" is
  clicked, and after a clear. It renders newest-first time `HH:MM:SS DD/MM`,
  level tag (Tin / Cảnh báo / Lỗi), area label, message; filter sends `?area=`;
  offline (fetch rejects / non-200) shows "Mở trên máy đang chạy DEXTER.exe để
  xem nhật ký." and keeps the last good list dimmed; clear uses `openDexDialog`
  confirm then `POST /desktop/logs/clear`; export builds
  `DEXTER-system-log.txt` from the events currently loaded. No
  `alert`/`confirm`/`prompt`.
- Device connection events from `UI` are no longer shown (the log is DEXTER's
  own event log now); the section subtitle says so.

## Testing

- Backend unit tests (`tests/test_forward_clusters.py`,
  `tests/test_forward_sessions.py`): cluster view shape (no mixed keys, counts,
  percent, sessions); status top-level shape; FloodWait reason regenerated from
  live `next_in` and matching the countdown after a tick; no forward-tab notice
  on skip.
- System log tests: rows persisted across Backend reopen in the same temp home,
  trim to 1000, area/level filtering, clear writes the audit line, messages
  contain no `http`, `t.me`, `@`, token; events emitted for start/stop, hold /
  resume, halt, cycle completion counts, retry, health/proxy finish, import.
- Local server tests (`tests/test_local.py`): `/desktop/logs` origin gate,
  preflight headers, GET filter, POST clear, persistence, private network
  header, no token required, Host check still enforced.
- Worker tests (`cloudflare/worker.test.mjs`): `/system-log.js` 200 GET-only,
  CSP unchanged, PAGE loads it after `/app.js`, terminal filter and note present,
  no removed modal ids.
- Panel tests (`tests/web_actions.mjs`): card shows cluster counts/totals and no
  session reason/countdown/fraction; chip priority when a sibling sends; detail
  account table and selected-session rows with filter; one-line reason title;
  live countdown from `next_in`; no stray top notice on skip.
- Real Chrome: `tests/check_layout.py` checks the card layout with a seeded
  5-session cluster and the detail dialog scroll/footer; `tests/browser.mjs`
  checks the terminal page rows, area filter, TXT export, clear dialog/audit
  line and offline note against the test controller.
- Gates before commit: `python -m unittest discover -s tests`,
  `python tests/check_web.py`, `python tests/check_layout.py`,
  `python tests/check_browser.py`, `python tests/check_desktop.py`,
  `node --test cloudflare/`.
