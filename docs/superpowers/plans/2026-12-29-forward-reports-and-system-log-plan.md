# Forward reports (1A) and local system log (2A) — implementation plan

**Goal:** make forward reports report cluster facts on cards and per-session facts
in the detail dialog (with a FloodWait reason that follows the live countdown,
and no stray per-group skip line at the top of the tab), and make the dashboard's
"Nhật ký hệ thống" page read a real persistent event log written by the local
DEXTER backend.

**Architecture:** `backend.py` aggregates each cluster without borrowing one
session's hold/reason/items and stores events in a `system_log` table in the
existing SQLite DB; `server.py` exposes tokenless CORS `GET /desktop/logs` and
`POST /desktop/logs/clear` for the dashboard origin; the panel
(`DEXTER-SESSION.html`) draws a cluster-only card and an account/detail dialog;
the Worker serves a new classic script `/system-log.js` (`cloudflare/systemlog.mjs`,
loaded from `PAGE`) that reads the local endpoints and replaces the browser-only
renderer. `UI` and `INIT` in `cloudflare/dashboard.mjs` are not edited.

**Tech Stack:** Python 3.12 stdlib (asyncio, sqlite3, unittest), Telethon fakes in
tests, vanilla browser JS, Cloudflare Worker ES modules, Node 22 test runner,
real Chrome via CDP (`tests/check_layout.py`, `tests/browser.mjs`), Playwright.

**Spec:** `docs/superpowers/specs/2026-12-29-forward-reports-and-system-log-design.md`
(commit `3f14c3f`).

**Execution:** inline TDD in this session, following the user's standing workflow
(test → commit → push → CI 3/3 → deploy Worker when `cloudflare/**` changed →
download/verify/backup/install EXE → `/health` 200).

## Global constraints

- UI strings, error reasons, reports and log messages are Vietnamese. No bare
  URLs or added text in forwarded messages; the "lời nhắn" input stays removed.
- `POST /forward` accepts only `start`, `stop`, `status`, `check`, `remove`,
  `clear`.
- One account belongs to at most one session/cluster; every session keeps its
  own queue, round, countdown and FloodWait hold (in-memory).
- A network-failed or refusing group never blocks siblings; no accepted group in
  a pass waits the normal gap and rebuilds the round; never halt the session for
  a per-group refusal.
- `cloudflare/dashboard.mjs`: only `PAGE` and `CSS` may change (never `UI`/`INIT`);
  do not reuse removed ids `#importModal`, `#proxyModal`, `#proxyClose`,
  `#importClose`. CSP stays `script-src 'self'`.
- Tests create temp homes/DBs/free ports; never touch the real profile or DB.
- No `alert`/`confirm`/`prompt` in the dashboard; use `openDexDialog` /
  `confirmAction` equivalents.
- Log messages never contain tokens, secrets, phone numbers, usernames, group
  links or per-group send/skip lines.
- Run tests with `.venv\Scripts\python.exe` and `$env:PYTHONIOENCODING='utf-8'`.
- Commit messages are UTF-8 without BOM (`[IO.File]::WriteAllText`), via
  `git commit -F .git\commit-msg.txt`.

## Review focus

- `forward_cluster` must not expose top-level `hold`, `reason`, `next_in`,
  `slot`, `round` or `items`; `forward_status` must not copy a first-cluster
  session shape to the top level.
- FloodWait reason span and displayed `next_in` are derived from the same state.
- Log writes must never break a run (wrapped) and must trim at `LOG_LIMIT`.
- `/desktop/logs*` must require `Origin == WEB_ORIGIN` (like `/desktop/ready`),
  keep the Host check, and be reachable without the controller token.
- No edits to `UI`/`INIT`; `system-log.mjs` must be safe to load after `app.js`
  even when `openDexDialog`/`element` are globals.

---

### Task 1: Clean cluster/session shape and live FloodWait reason

**Files:** `login/control/backend.py` (`_forward_session_view` ~1890,
`forward_cluster` ~1907, `forward_status` ~3098, `_forward_hold` ~3732),
`tests/test_forward_sessions.py`, `tests/test_forward_clusters.py`,
`tests/test_local.py` (15 `forward_status()` assertions).

1. Write failing tests in `tests/test_forward_sessions.py`:
   - `test_cluster_view_has_no_single_session_fields`: after starting a 2-account,
     2-group cluster, `view = b.forward_cluster(cid)` has keys `{id, link,
     created, phase, running, sending, holding, paused, done, pending, skipped,
     total, percent, sessions, count}` and none of `hold`, `reason`, `next_in`,
     `slot`, `round`, `items`; each session has `items`, `slot`, `round`.
   - `test_status_view_drops_mixed_top_level_fields`: `status =
     b.forward_status()` has only `saved`, `slots`, `clusters`, `count`,
     `running`, `phase` at top level (no `items`/`hold`/`reason`/`next_in`/`done`/
     `pending`/`skipped`/`total`/`slot`/`round`); `count == len(clusters)`.
   - `test_cluster_counts_and_percent`: with one sent, one skipped, one pending
     row across sessions, assert `done`, `skipped`, `pending`, `total`,
     `percent == round(100*done/total)` and `phase == "running"`, `sending >= 1`.
   - `test_hold_reason_follows_live_next_in`: hold one session with
     `FloodWaitError(seconds=714)`; read `s["reason"]` and `s["next_in"]` from
     `forward_cluster`; assert reason contains `_forward_span(s["next_in"])`
     and not the initial span after the hold has ticked (tick via
     `_forward_wait` or wait until `next_in < 714`); assert the text template
     `Telegram yêu cầu đợi <span>. Cụm tự chạy tiếp khi hết đợi.`.
   - `test_cluster_not_running_while_only_holding`: `sending` is 0 and `holding`
     is 1 for a single held session; `phase == "running"` while held (task
     running) and chip priority is a panel concern.
2. Update existing assertions:
   - `tests/test_forward_clusters.py`: replace `view["items"]`/`view["hold"]`
     reads with `view["sessions"][...]["items"]` / `session["hold"]`; drop the
     notice assertion if it asserted the skip line.
   - `tests/test_local.py` lines using `self.b.forward_status()[key]`: add a
     helper in `Local`, e.g. `def forward_one(self): return
     self.b.forward_status()["clusters"][0]["sessions"][0]`, and rewrite
     `status["phase"]`, `["done"]`, `["pending"]`, `["total"]`, `["hold"]`,
     `["reason"]`, `["next_in"]`, `["running"]` via that session view; aggregate
     checks via `["clusters"][0]`.
3. Run the new tests, watch them fail.
4. Implement:
   - `_forward_session_view`: compute `hold = state.get("hold", "")`,
     `next_in = int(state.get("next_in", 0) or 0)` when `hold`, `reason =
     _forward_flood_reason(next_in) if hold else (state.get("reason") or
     session["reason"] or "")`. Add helper
     `def _forward_flood_reason(seconds): return (f"Telegram yêu cầu đợi
     {_forward_span(seconds)}. Cụm tự chạy tiếp khi hết đợi.")` near
     `_forward_span`, and use it in `_forward_hold`.
   - `_forward_hold`: set `state["next_in"] = seconds` before `_forward_wait`
     and use `_forward_flood_reason(seconds)` for the stored reason; keep
     clearing hold/reason/next_in in `finally`.
   - `forward_cluster`: return only the keys listed above; `percent =
     round(100*done/total) if total else 0`; `sending = sum(s["running"] and not
     s["hold"])`, `holding = sum(1 for s if s["hold"])`, `paused = sum(not
     running and phase == "paused")`; `phase`: `running` if any running, else
     `paused` if any paused, else `ready` if link else `idle`.
   - `forward_status`: return `{saved, slots, clusters, count: len(clusters),
     running: any(c["running"] for c in clusters), phase: "running" if ...
     else "paused" if any paused else ("ready" if clusters else "idle")}`.
5. Verify: `.venv\Scripts\python.exe -m unittest tests.test_forward_sessions
   tests.test_forward_clusters tests.test_local -v` (or discover) green.

### Task 2: Quiet forward top bar (no stray per-group notices)

**Files:** `login/control/backend.py` (`_forward_connect` ~3390, `_forward_one`
~3602, `_forward_retry` ~3630, `_forward_skip` ~3638), tests in
`tests/test_forward_clusters.py` / `tests/test_forward_sessions.py`.

1. Failing tests:
   - `test_skip_does_not_write_top_notice`: drive a pass where one group is
     skipped (`ForwardSkip` or a refusing error); assert
     `b.notice_tab != "forward"` or `"Bỏ qua" not in b.notice`, and the row is
     still `skipped` with its Vietnamese note and siblings continue.
   - `test_retry_and_connect_do_not_write_top_notice`: while a transient network
     error retries, `b.notice` contains no group link/key.
2. Implement: remove the `notice_tab/notice` assignments in `_forward_skip`,
   `_forward_retry`, the retry branch of `_forward_one`, and `_forward_connect`.
   Keep notices for start/stop/halt/round wait announcements (they contain no
   group keys/links) and for `_forward_halt` (session reason).
3. Check `tests/web_actions.mjs:378` / any test expecting the old forward notice;
   update to assert no `Bỏ qua username:` line is rendered in `#teleNote` while
   on the forward tab.
4. Verify: targeted unittest + `python tests/check_web.py` later.

### Task 3: Persistent system log in backend

**Files:** `login/control/backend.py` (DB init ~1792–1821, new methods near
forward DB helpers; hooks in `_forward_begin`, `forward_stop`, `_forward_halt`,
`_forward_hold`, `_forward_one`, `_forward_retry`, `_forward_run`,
`forward_remove`, `forward_clear`, `forward_check`, `_bulk_run`, `_proxy_run`,
`run`/`_attempt`, `configure`, `import_session`, `import_many`, `forget`,
`forget_many`), new `tests/test_system_log.py`.

1. Failing tests in `tests/test_system_log.py` (temp home, `Backend` like
   `tests/test_forward_sessions.py`):
   - `test_schema_and_newest_first`: `b.log_event("forward", "Bắt đầu cụm #1.")`
     then second event → `b.system_logs()` returns newest first with keys `id`,
     `at`, `level`, `area`, `message`.
   - `test_persists_across_reopen`: write events, `await b.close()`, construct a
     new `Backend` on the same home → events still there; app start line
     "DEXTER khởi động" present.
   - `test_trim_to_limit`: insert `LOG_LIMIT + 15` events (call
     `log_event` in a loop; keep the test fast by using direct SQL or the
     helper; assert `len(system_logs(limit=2000)) == LOG_LIMIT` and oldest ids
     dropped).
   - `test_filter_and_clear`: `system_logs(area="proxy")` returns only proxy;
     `clear_logs()` empties then appends one `system` line "Đã xoá nhật ký hệ
     thống."; `system_logs(area="")` contains it.
   - `test_messages_strip_links_and_secrets`: `log_event("forward",
     "Bỏ qua https://t.me/nhoma t.me/nhomb @user token=abc")` → stored message
     has no `http`, `t.me/`, `@user`, `token=`.
   - `test_forward_events` (extend `ForwardFake`-like fakes in
     `test_forward_sessions.py` style or reuse its classes):
     - start/stop cluster writes `forward` lines with cluster/slot counts;
     - FloodWait `FloodWaitError(seconds=1)` writes hold (`warn`) and
       auto-resume lines; halt (`AuthKeyUnregisteredError`) writes `error` with
       the Vietnamese reason; no event contains a group link/username;
     - a full pass cycle (`forward_cycle`) writes round completion with
       sent/skipped counts (capture before `forward_cycle` deletes rows);
     - no event per group skip.
   - `test_account_proxy_system_events`: configure writes a line; proxy check
     finish (`_proxy_run` with a temp proxy list or direct job) writes
     alive/dead counts; bulk health finish writes count.
2. Run tests, watch fail.
3. Implement:
   - Constants `LOG_LIMIT = 1000`, `LOG_AREAS = ("forward","account","proxy","system")`.
   - DB init: `CREATE TABLE IF NOT EXISTS system_log(id INTEGER PRIMARY KEY
     AUTOINCREMENT, at INTEGER NOT NULL, level TEXT NOT NULL DEFAULT 'info',
     area TEXT NOT NULL DEFAULT 'system', message TEXT NOT NULL DEFAULT '')`.
   - `log_event(self, area, message, level="info")`: sanitize via
     `_log_text(message)` (collapse whitespace; strip `https?://\S+`,
     `t\.me/\S+`, `@\w+`, `token[=:]\S+`; cut to 300 chars), insert with
     `int(time.time())`, then trim in the same transaction:
     `DELETE FROM system_log WHERE id IN (SELECT id FROM system_log ORDER BY id
     DESC LIMIT -1 OFFSET ?)` with `(LOG_LIMIT,)`; wrap the whole call in
     `try/except Exception` so a log failure never breaks the caller.
   - `system_logs(self, limit=300, area="")`: validate area (empty or in
     `LOG_AREAS`), clamp limit 1..LOG_LIMIT, `SELECT id,at,level,area,message
     FROM system_log [WHERE area=?] ORDER BY id DESC LIMIT ?`.
   - `clear_logs(self)`: `DELETE FROM system_log`, then `log_event("system",
     "Đã xoá nhật ký hệ thống.")`.
   - Hook calls (messages exactly, no links):
     - init: `log_event("system", f"DEXTER khởi động, phiên bản {VERSION}.")`
     - `forward_check`: `log_event("forward", f"Đã lưu cụm #{cid} · {len(valid)}
       nhóm · {made} tài khoản.")`
     - `_forward_begin`: per started session `log_event("forward", f"Bắt đầu
       cụm #{cid} · tài khoản #{slot} · {pending} nhóm chờ.")` (pending counted
       before task runs, or use existing `total` per slot; simplest: count
       rows pending at start).
     - `forward_stop`: `Đã dừng tài khoản #{slot} (cụm #{cid}).` /
       `Đã dừng cụm #{cid}.` / `Đã dừng mọi cụm chuyển tiếp.`
     - `forward_start` op remove/clear: `Đã xoá cụm #{cid}.` / `Đã xoá mọi cụm
       chuyển tiếp.` (or in `forward_remove`/`forward_clear` to cover internal
       callers once).
     - `_forward_halt`: `error`, `Tài khoản #{slot} (cụm #{cid}) dừng:
       {reason}`.
     - `_forward_hold`: on entry `warn`, `Tài khoản #{slot} (cụm #{cid}) chờ
       Telegram {_forward_span(seconds)}.`; after a completed wait while
       `state["running"]` is still true: `info`, `Tài khoản #{slot} (cụm
       #{cid}) tự chạy tiếp sau khi hết đợi.`
     - `_forward_one` transient retry: `warn`, `Tài khoản #{slot}: lỗi mạng,
       thử lại sau {wait} giây.`; `_forward_retry`: `warn`, `Tài khoản #{slot}:
       mất kết nối, để lại nhóm cho vòng sau.`
     - `_forward_run` before each `forward_cycle`: compute `sent`/`skipped`
       counts from `self.forward_rows(round_no)`; after cycle:
       `Tài khoản #{slot} xong vòng: {sent} đã gửi, {skipped} bỏ qua.` (and in
       the `passed == 0` branch first `warn`, `Tài khoản #{slot}: không nhóm
       nào nhận bài, chờ {next_in} giây rồi dựng vòng mới.`).
     - `_bulk_run` finally: `account` (health/connect/check) or `system` (stop):
       `Đã kiểm tra sức khoẻ {len(slots)} tài khoản.` / `Đã hoàn tất thao tác
       hàng loạt cho {len(slots)} tài khoản.`
     - `_proxy_run` finally: `proxy`, `Đã kiểm tra {len(rows)} proxy:
       {alive} sống, {dead} chết.`
     - `configure`: `account`, `Đã lưu API ID/Hash.`
     - `import_session` success / `import_many` finish / forget / `_attempt`
       success: one `account` line each (`Đã nhập phiên cho slot #{n}.`,
       `Đã nhập {ok} phiên, {failed} lỗi.`, `Đã xoá tài khoản slot #{n}.` /
       `Đã xoá {n} tài khoản.`, `Đăng nhập slot #{n} thành công.`). Inspect the
       exact locals at each hook while implementing; never include phone or
       username.
4. Verify: `.venv\Scripts\python.exe -m unittest tests.test_system_log -v`.

### Task 4: Local endpoints `/desktop/logs` and `/desktop/logs/clear`

**Files:** `login/control/server.py` (dispatch ~230), `tests/test_local.py`.

1. Failing tests in `tests/test_local.py` `Local` class (reuse `web` headers
   dict `{"origin":WEB_ORIGIN,"host":self.ctrl.host,"sec-fetch-site":"cross-site"}`):
   - `test_logs_route_requires_dashboard_origin`: no origin / other origin → 403;
     wrong Host → 403; `GET /desktop/logs` with web headers (no `X-Dexter`) →
     200, `{"events": [...]}` with seeded `b.log_event(...)` rows newest first,
     `Access-Control-Allow-Origin: WEB_ORIGIN`, `Vary: Origin`,
     `Access-Control-Allow-Private-Network: true` present in `last_headers`.
   - `test_logs_route_filter_and_preflight`: `GET /desktop/logs?area=proxy` returns
     only proxy rows; `OPTIONS /desktop/logs` → 204 with `Access-Control-Allow-
     Methods` containing GET and POST/OPTIONS, `Access-Control-Allow-Headers`
     containing Content-Type.
   - `test_logs_clear_post`: `POST /desktop/logs/clear` with web headers +
     `content-type: application/json` body `{}` → 200 `{"ok": true}`; a second
     GET has only the clear audit line; POST without JSON content type or wrong
     origin → 403.
   - `test_logs_persist_across_restart`: write event, close controller, start a
     new `Controller` on same temp home, GET returns the event (plus startup
     line).
2. Implement in `server.py::dispatch`, right after the `/desktop/ready` block
   (still before the `sec-fetch-site` gate):
   - `path_only = path.split("?")[0]`
   - if `path_only in ("/desktop/logs", "/desktop/logs/clear") and
     h.get("origin") == WEB_ORIGIN`:
     - build `cors` with `Access-Control-Allow-Origin: {WEB_ORIGIN}\r\nVary:
       Origin\r\nAccess-Control-Allow-Methods: GET, POST, OPTIONS\r\nAccess-
       Control-Allow-Headers: Content-Type\r\nAccess-Control-Allow-Private-
       Network: true\r\n`
     - `OPTIONS` → `204, {}, cors`
     - `GET /desktop/logs`: parse `area`/`limit` via `urllib.parse.parse_qs`;
       `return 200, {"events": self.backend.system_logs(limit=..., area=area)}, cors`
       (bad int → default; unknown area → 400 Problem or empty? Use
       `system_logs` validation: unknown area → Problem → 409 handled; simpler:
       ignore unknown and pass through).
     - `POST /desktop/logs/clear`: require
       `h.get("content-type","").split(";")[0] == "application/json"` else 403;
       `self.backend.clear_logs()`; return `200, {"ok": True, "events":
       self.backend.system_logs()}, cors`.
   - Do not add a token requirement; keep Host check first.
3. Verify: `.venv\Scripts\python.exe -m unittest tests.test_local -v`.

### Task 5: Panel — cluster card and detail dialog

**Files:** `login/control/DEXTER-SESSION.html` (JS 1905–2155, HTML 557–649, CSS
330–413, drawForward 2156–2281), `tests/web_actions.mjs`, `tests/check_layout.py`.

1. Failing tests in `tests/web_actions.mjs` (after the existing forward flow):
   - Card shape: seed `drawForwardClusters` with a 2-session cluster (one sending
     one holding, `done=3, skipped=1, total=10, percent=30, sending=1, holding=1,
     paused=0, phase="running"`): chip is `"đang gửi"`; body line contains
     `"1 phiên đang gửi · 1 chờ Telegram"`, `"Đã gửi 3 · Bỏ qua 1"`; card has
     no `"chờ Telegram "` countdown, no `"/"` fraction, no `.fw-card-why` reason;
     bar width `30%`; footer text `30%`.
   - Chip priority: a cluster with only `holding=1, running=true` → `"chờ
     Telegram"`; paused only → `"tạm dừng"`; done → `"hoàn tất"` or `"sẵn
     sàng"` per implementation.
   - Detail dialog: open the seeded cluster (click card); `forwardViewSessionList`
     has one row per account showing slot, counts, chip, countdown when holding,
     reason for the holding session, Dừng/Bắt đầu button; clicking/selecting a
     row (via `row.onclick()`) switches `forwardViewList` to that session's
     `items` only; filter `#forwardViewFilter` value `"sent"` + `onchange` shows
     only sent rows, `"skipped"` only skipped, `"pending"` pending, `""` all;
     each row reason has `title` equal to full note and class one-line clamp;
     footer buttons stay (`forwardViewEdit`, `forwardViewCloseFoot`), cluster
     `forwardViewStop` only when running.
   - Old mixed-hold card test (lines 502–517) is replaced by the new card
     expectation; `#forwardViewReason` is removed or left empty for cluster
     level.
   - Top bar: after a skip action seeded via `b.notice` (`Bỏ qua username:...`),
     the forward tab's `#teleNote` shows nothing (handled in Task 2 tests).
2. Implement:
   - `forwardState` add `focus:0, filter:""`.
   - `forwardChipLabel(c)`: if `c.sending>0 || (c.running && !c.holding)` →
     `"đang gửi"`; else if `c.holding>0` → `"chờ Telegram"`; else if
     `c.paused>0 || c.phase==="paused"` → `"tạm dừng"`; else if
     `(c.pending||0)===0 && (c.total||0)>0` → `"xong vòng"`; else `"sẵn sàng"`.
     `forwardSessionChip(s)` stays per-session (`hold` → chờ Telegram, `running`
     → đang gửi, paused, done, ready).
   - `forwardSessionSummary(c)`: use `c.sending`, `c.holding`, `c.paused`.
   - `drawForwardClusters`: signature uses cluster aggregate fields
     (`id, link, created, phase, running, sending, holding, paused, done,
     pending, skipped, total, percent` and per-session `id,slot,running,hold,
     next_in,phase,done,skipped,total` as needed for live redraw when dialog
     open); card body: link (`t.me/...`), summary line(s), totals line
     `Đã gửi {done} · Bỏ qua {skipped}`, percent bar `c.percent`, footer
     Bắt đầu/Dừng, Sửa, Xoá, `{percent}%`. No per-session reason/countdown.
   - Detail dialog HTML: keep `#forwardViewTitle`, `#forwardViewChip`,
     `#forwardViewMeta`, `#forwardViewSessions`, `#forwardViewSessionList`,
     `#forwardViewRows`, `#forwardViewList`, `#forwardViewEmpty`; remove
     `#forwardViewReason`; add filter `<select id="forwardViewFilter">` with
     options `""` Tất cả, `sent` Đã gửi, `skipped` Bỏ qua, `pending` Chờ gửi.
     Update the dialog tables: account rows (`Tài khoản / Trạng thái / Tiến độ`
     or 3-col grid) and group rows (`Nhóm / Trạng thái / Lý do`).
   - `openForwardView(cid)`: set view, focus 0, filter ""; fill meta
     (`Đã gửi X · Bỏ qua Y · tổng Z nhóm` + summary, link), draw accounts and
     selected session's rows. `drawForwardView()` re-renders while open from
     current `data` on each poll (`drawForward` calls it if dialog open).
   - `drawForwardSessions(c)`: build account rows; selected row gets class
     `picked` and `aria-pressed`/similar; `li.onclick` selects session
     (`forwardState.focus=s.id; drawForwardView()`); Dừng/Bắt đầu button uses
     `e.stopPropagation()` and `forwardSend({do, id:c.id, session:s.id})`;
     meta shows `done/total nhóm`, skipped, countdown `chờ {clock}` when hold or
     `kế tiếp {clock}` when `next_in>0 && running`, reason in
     `<small class="fail fw-why" title="{reason}">{reason}</small>`;
     `forwardViewMeta`/session reason uses the server text.
   - `drawForwardViewRows(c)`: filter `(s.items||[])` by `forwardState.filter`
     (`state === filter` when non-empty); each row `<li class="fw-row state">`
     with `<b>link</b>`, `<span class="fw-state">`, `<small title=fullNote
     class="fw-why">{note}</small>`; header row stays.
   - `drawForward()`: current cluster `f = forwardCurrent()`;
     `items = (f?.sessions?.[0]?.items)||[]`; `running = !!f?.running`;
     `holding` derived from `f.holding>0`; `statusText` uses cluster aggregates
     (e.g. `Cụm #id đang gửi: X đã gửi, Y bỏ qua, Z nhóm chờ` plus summary) —
     never `f.slot`, `f.round`, `f.hold`, `f.reason`, `f.next_in`, `f.items`;
     `forwardChanged(f)` compares against `(f.sessions||[])` first slot (all
     sessions share the list): `form.slots.length===1 && form.slots[0]===
     (f.sessions?.[0]?.slot||0)` (or single-session check); `forwardLoadForm(f)`
     loads `(f.sessions||[])[0]?.items||[]` (remove `f.items` fallback).
   - `closeForwardView`: reset focus/filter.
   - CSS: add `.fw-card-totals`, `.fw-why` one-line clamp (`white-space:nowrap;
     overflow:hidden; text-overflow:ellipsis` for card/session/row reasons),
     `.fw-session.picked`, filter toolbar; keep `#forwardRowsList,
     #forwardViewList, #forwardViewSessionList` max-height 300px scroll and
     dialog footer layout. Ensure `#forwardViewSessionList` rows still fit the
     layout gates.
   - Update `tests/check_layout.py` `seed()` and forward checks: seed clusters
     with `sessions` wrapping items, no cluster-level hold/reason/next_in;
     update assertions that read old card meta/reason; add detail dialog check
     (open card, account rows, pick a holding session and see its countdown +
     reason, filter skipped).
3. Verify: `python tests/check_web.py`, `python tests/check_layout.py`.

### Task 6: Web system log script, route and terminal page

**Files:** new `cloudflare/systemlog.mjs`, `cloudflare/worker.mjs`,
`cloudflare/dashboard.mjs` (`PAGE` terminal section + script tag, `CSS`
terminal additions only), `cloudflare/worker.test.mjs`, `tests/browser.mjs`.

1. Failing tests in `cloudflare/worker.test.mjs`:
   - `/system-log.js` returns 200 GET with `application/javascript`, 405 on POST;
     CSP header unchanged (`script-src 'self'`); `/` page contains
     `<script defer src="/system-log.js"></script>` after `/app.js`, contains
     `id="logArea"` with options for `forward`, `account`, `proxy`, `system`, and
     `id="logNote"`, keeps `#eventLog`, `#exportLogs`, `#clearLogs`, and contains
     none of `importModal`, `proxyModal`, `proxyClose`, `importClose`.
   - `/style.css` includes `.event-row` new grid/level classes (e.g.
     `.event-level`).
   - `UI`/`INIT` untouched: existing tests for removed content still pass
     (`cloudflare/settings.test.mjs` etc.).
2. Failing Chrome test in `tests/browser.mjs`: navigate to `/#terminal`
   (hash for terminal page), seed local controller with `b.log_event(...)` rows
   (the test runs a real test controller via `attachLocal`; add route in the test
   if needed to call the controller? `browser.mjs` talks to a controller process
   started by `check_browser.py`; check how it can seed — use a special test-only
   HTTP call via token if available, or seed through the backend object passed
   from Python; inspect `tests/browser.mjs` + `tests/check_browser.py` and
   expose a seed hook there (test-only, temp home)). Assert: terminal page
   shows rows newest-first with time, level tag, area label, message; selecting
   `#logArea` = `proxy` filters to proxy rows only; `#exportLogs` click triggers
   a download named `DEXTER-system-log.txt` (Playwright download event or stub);
   `#clearLogs` opens the `#dexDialog` confirm, confirming calls POST clear and
   the list refreshes to the audit line; when the controller is closed/unreachable
   the page shows "Mở trên máy đang chạy DEXTER.exe để xem nhật ký."; no
   console/page errors.
3. Implement:
   - `cloudflare/systemlog.mjs`: export `SYSTEM_LOG` classic script string:
     - guard IIFE; `const APP="http://127.0.0.1:18769/desktop/logs";`
     - tags: `forward: "Chuyển tiếp"`, `account: "Tài khoản"`, `proxy:
       "Proxy"`, `system: "Hệ thống"`; levels `info/warn/error`.
     - `let events=[],area="",lastOk=false,timer=0;`
     - `window.appendEvent=function(){}`; `window.renderLogs=function(){
       render();}` (replace the old browser-list renderer; `logs` lexical is
       private to UI and stays unused).
     - `render()` draws into `#eventLog`: when `!events.length` show hint (if
       offline: `#logNote` shows "Mở trên máy đang chạy DEXTER.exe để xem nhật
       ký." and log shows "Chưa đọc được nhật ký từ DEXTER.exe." or keeps last
       events dimmed); each row `div.event-row` with `time` (HH:MM:SS DD/MM from
       `at*1000`), `span.event-level.level-<level>` (VI labels: info "Tin",
       warn "Cảnh báo", error "Lỗi"; or keep raw level? use "Tin/Cảnh báo/Lỗi"),
       `span.event-area` (area label), `span.event-message` (textContent).
     - `load()`: `fetch(APP+(area?"?area="+encodeURIComponent(area):""),
       {cache:"no-store",credentials:"omit",signal:AbortSignal.timeout(4000)})`
       → json `.events`; on failure `lastOk=false`, keep last events, update
       note; on success `lastOk=true`, `#logNote` shows
       `Cập nhật lúc HH:MM:SS · <n> sự kiện` or the section hint.
     - `active()`: terminal page section `[data-page="terminal"]` not hidden and
       `document.visibilityState !== "hidden"`.
     - timer: `setInterval(()=>{if(active())load()},5000)`; also listen
       `hashchange`, `visibilitychange`, `#logArea.onchange` (set `area`, load);
       initial `load()` if active.
     - clone `#exportLogs` and `#clearLogs` (`replaceWith(clone)`) to drop old
       app.js listeners; new listeners: export builds text
       `time | LEVEL | area | message` from `events`, downloads
       `DEXTER-system-log.txt`; clear uses `window.openDexDialog({title:"Xóa
       nhật ký",message:"Xóa toàn bộ nhật ký hệ thống đã lưu trên máy này?",
       kind:"danger",ok:"Xóa nhật ký"})` then `fetch(APP+"/clear",{method:
       "POST",headers:{"Content-Type":"application/json"},body:"{}"})` and
       `load()`.
     - No `alert/confirm/prompt`; all DOM via `document.createElement` /
       `textContent` (no innerHTML with messages).
   - `cloudflare/worker.mjs`: import `SYSTEM_LOG`, add
     `if(path==="/system-log.js")return reply(SYSTEM_LOG,200,"application/javascript; charset=utf-8");`
     after `/app.js`.
   - `cloudflare/dashboard.mjs` via a small Python patcher script (regex find
     JSON string, `json.loads`, apply exact replacements, `json.dumps` back with
     `ensure_ascii=False` matching file style — inspect the file's escaping
     style first; safest: edit the literal string in place with escaped
     substrings using a script that writes UTF-8 and verify with
     `node --test cloudflare/` + `python tests/check_web.py`):
     - `PAGE` terminal section: heading `Nhật ký hệ thống`, subtitle
       `Sự kiện thật do DEXTER.exe ghi lại trên máy này: chuyển tiếp, tài khoản,
       proxy và hệ thống. Tối đa 1000 mục.`; add `<label ...>Khu vực<select
       id="logArea">…</select></label>` and `<span id="logNote" role="status"
       class="muted"></span>` inside `.buttons` (or a `.log-tools` div); keep
       `#exportLogs`, `#clearLogs`, `#eventLog`; note text `Chỉ xem được trên máy
       đang chạy DEXTER.exe. Không ghi token, mã kết nối hay link nhóm.`; script
       tag `<script defer src="/system-log.js"></script>` after `/app.js`.
     - `CSS`: extend terminal block with `.log-tools`, `.event-row` 4-column
       grid (`time level area message`), `.event-level`, `.level-warn`,
       `.level-error`, `.event-area`, `.event-log.offline{opacity:.6}`,
       responsive collapse under narrow width.
   - Update `tests/web_actions.mjs` source-extraction if `PAGE` script tags
     change? (web_actions reads local panel, not dashboard; `check_browser`
     uses Worker handle so fine.)
4. Verify: `node --test cloudflare/`, `python tests/check_browser.py`.

### Task 7: Full gates, docs, release

1. Run all gates:
   - `.venv\Scripts\python.exe -m unittest discover -s tests`
   - `.venv\Scripts\python.exe tests\check_web.py`
   - `.venv\Scripts\python.exe tests\check_layout.py`
   - `.venv\Scripts\python.exe tests\check_browser.py`
   - `.venv\Scripts\python.exe tests\check_desktop.py`
   - `node --test cloudflare/`
2. Note `tests/browser.mjs` intercepts the production origin with the checked-out
   Worker; make sure `attachLocal`/`localhop.mjs` allows `/desktop/logs*`
   cross-origin (the route checks `Origin == WEB_ORIGIN` before the
   sec-fetch-site gate, so localhop can forward as-is; verify Host header).
3. Commit (docs + code) without BOM, push, wait CI 3/3; deploy Worker with
   `wrangler deploy` (credentials under
   `%APPDATA%\xdg.config\.wrangler\config\default.toml`; check prior deploy
   commands in `%TEMP%\opencode` or use `npx wrangler deploy`); download
   `desktop-latest` EXE + `SHA256.txt`, verify SHA-256, stop running DEXTER.exe,
   backup old EXE to `%TEMP%\opencode\exe-backup-<sha>`, install to
   `C:\Users\DEXTER\Desktop\DEXTER.exe`, restart, confirm `/health` 200.
4. Update design doc if any behaviour differs from this plan; commit.
