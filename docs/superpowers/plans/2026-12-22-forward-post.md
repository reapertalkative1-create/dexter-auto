# Forward One Channel Post Into Joined Groups — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** Add a FORWARD page feature that sends one channel-post link from one usable saved account into a pasted list of groups, in random order, paced 150–180s, resuming where it stopped.

**Architecture:** A single background task in `Backend` owns one in-memory `forward` state dict; the queue and settings live in SQLite (`forward_group` table plus `forward_*` keys in `settings`). `server.py` gets one POST route `/forward` and includes `forward_status()` in the `/accounts` snapshot. The panel HTML gets the FORWARD block, and the Worker's `panelPage()` un-hides the embedded control panel for `view === "forward"`.

**Tech Stack:** Python 3 asyncio + Telethon 1.42 (already in use), SQLite (already in use), vanilla JS panel, Cloudflare Worker string template.

**Spec:** `docs/superpowers/specs/2026-12-22-forward-post-design.md`

## Global Constraints

- Only `.session` files; never overwrite a live session file (the run works on a temporary copy).
- Never auto-delete an account; the 95 `reauth` rows stay in the account table.
- Never auto-join a group except redeeming an invite link the user pasted.
- Proxy choice comes from `proxy_for_run(slot)` only, so "Proxy (nếu có)" / "Mạng nhà" applies to the whole run.
- Never `time.sleep()` in `async def`; always `await asyncio.sleep()`.
- Panel text is Vietnamese, matching the existing panel tone.
- Every page fills the window; no new `max-width` on `main`.
- Tests live in `tests/test_local.py`; CI runs `unittest discover -s tests`, so no scratch file in `tests/`.
- Commit message goes through a file and `git commit -F` (PowerShell quoting).

## Review Focus

- Every accepted spelling of one group (`https://t.me/Team/`, `t.me/team?single`, `@team`, `/s/team`, `t.me/team/12`, `tg://resolve?domain=team`) folds to one key — otherwise one round sends twice.
- Pasting the same group twice must not double-send in one round.
- Stop pressed while the task is sleeping 150–180s must end the task within one second, not after the sleep.
- A group the account left, cannot write to, or whose invite expired must not abort the whole run.
- Resuming must never re-send a group already marked `sent` in the same round.

---

### Task 1: Parse and normalise group and post links

**Files:**
- Modify: `login/control/backend.py` (module level, near `_probe_text`)
- Test: `tests/test_local.py` (`test_forward_links_are_normalised`)

**Interfaces:**
- Produces: `_resolve_link(text) -> (kind, value)` and `_group_key(text) -> str` returning `"username:<lower>"`, `"id:<n>"`, `"invite:<case-sensitive hash>"`, or `""`. `_post_link(text) -> str` returning `https://t.me/<name>/<n>` or `""`.
- Produces: `ForwardSkip` exception for one group that cannot take the post.
- Consumes: nothing.

- [x] **Step 1: Write the failing test**

```python
def test_forward_links_are_normalised(self):
    from backend import _group_key, _post_link
    for text in ("https://t.me/TeamBanHang/", "t.me/TeamBanHang?single",
                 "@TeamBanHang", "https://www.telegram.me/TeamBanHang#top",
                 " https://t.me/s/TeamBanHang ", "t.me/TeamBanHang/123",
                 "t.me/TeamBanHang/123/456", "tg://resolve?domain=TeamBanHang"):
        self.assertEqual(_group_key(text), "username:teambanhang", text)
    self.assertEqual(_group_key("https://t.me/c/1234567/9"), "id:1234567")
    self.assertEqual(_group_key("t.me/+AbCdEfGhIj"), "invite:AbCdEfGhIj")
    self.assertEqual(_post_link("t.me/kenh/123?single"), "https://t.me/kenh/123")
```

- [x] **Step 2: Run test to verify it fails** — FAIL with `ImportError` for `_group_key`.

- [x] **Step 3: Implement the parser audit** — `_tme_path`, `_tg_deeplink`, `_resolve_link`, `_group_key`, `_post_link`, `USERNAME`, `INVITE`, `RESERVED_PATHS`:

  - Accept `t.me/<name>`, `t.me/<name>/<msg>`, `t.me/<name>/<topic>/<msg>`, `t.me/s/<name>`, `@name`, `tg://resolve?domain=`, `t.me/c/<id>`, `t.me/+hash`, `t.me/joinchat/<hash>`, `tg://join?invite=`.
  - Reject reserved paths (`addstickers`, `share`, `proxy`, `socks`, `login`, `setlanguage`, `confirmphone`, `invoice`, `contact`), all-numeric names, non-http(s) schemes (`ftp://`), bare `t.me/+`, invite hashes outside 8–64 chars, non-digit `/c/` ids.
  - Post links: exactly `<name>/<digits>` (slash `/s/` prefix stripped), normalised to `https://t.me/<name>/<int>`; bare channel links and `@name` rejected.
  - Invite hashes keep their case; usernames are lowercased. Query strings, fragments and trailing slashes are dropped.

- [x] **Step 4: Run test to verify it passes** — PASS.

- [x] **Step 5: Commit** — part of "Add forward backend: parse links, keep the queue, send with a pause".

---

### Task 2: Persist the queue

**Files:**
- Modify: `login/control/backend.py` (`Backend.__init__`, storage methods, `Registry.setting` / `set_setting`)
- Test: `tests/test_local.py` (`test_forward_queue_and_route`)

**Interfaces:**
- Produces: `forward_group(round, key, link, title, state, note, at, PRIMARY KEY(round, key))` table.
- Produces: `forward_save(slot, link, text)`, `forward_restore() -> {"slot","link","text","round"}`, `forward_clear()`, `forward_write(items)`, `forward_rows(round_no)`, `forward_mark(round_no, key, state, note)`, `forward_cycle(round_no)`.
- Consumes: `self.db`, `self.registry.setting`, `self.registry.set_setting`.

- [x] **Step 1: Write the failing test** — check 5 pasted lines normalise to 3 unique keys plus 1 invalid line, stored as `pending` under a new round; bad post link and unknown `do` return HTTP 409 with a Vietnamese error; `stop` keeps the queue, `clear` wipes rows and saved link.

- [x] **Step 2: Run it, expect failure** — `AttributeError` for `forward_restore`.

- [x] **Step 3: Implement the storage** — create the table in `Backend.__init__`; keys `forward_slot`, `forward_link`, `forward_text`, `forward_round` in `settings`; `forward_write` deletes old rows and starts a new round from unique, well-formed groups.

- [x] **Step 4: Run it, expect PASS.**

- [x] **Step 5: Commit** — part of the forward backend commit.

---

### Task 3: Check the pasted list (offline)

**Files:**
- Modify: `login/control/backend.py`
- Test: `tests/test_local.py`

**Interfaces:**
- Produces: `forward_links(raw) -> [{"link","key","state":"pending"|"invalid","note"}]` and `forward_check(data) -> {"items","valid","invalid","link","text","status"}`.
- Consumes: `_post_link`, `_group_key`, `self.forward_save`, `self.forward_write`, `self.credentials`.

- [x] **Step 1: Write the failing test** — valid/invalid counts, duplicate folding, link normalisation, HTTP 409 errors for a bad post link and an unknown action.

- [x] **Step 2: Run it, expect failure.**

- [x] **Step 3: Implement `forward_check`** — validate the account and credentials, normalise the post link, enforce 1024-character caption and 200-group cap, split on lines and commas, drop duplicates by key, report unusable lines as `invalid` ("Link không phải nhóm Telegram."), save settings and write only valid groups as a new round. Never opens Telegram.

- [x] **Step 4: Run it, expect PASS.**

- [x] **Step 5: Commit** — part of the forward backend commit.

---

### Task 4: The sending loop

**Files:**
- Modify: `login/control/backend.py`
- Test: `tests/test_local.py` (all `test_forward_*` run tests)

**Interfaces:**
- Produces: `forward_start(data)` handling `start`, `continue`, `restart`, `stop`, `clear`, `status`, `check`; `_forward_begin(gap=None, retry_wait=None)`; `_forward_run`; `_forward_one`; `_forward_chat`; `_forward_skip`; `_forward_halt`; `_forward_wait`; `forward_status()`; `forward_saved()`.
- Consumes: `FORWARD_GAP = (150, 180)`, `FORWARD_LINKS = 200`, `FORWARD_TEXT = 1024`, `FORWARD_TIMEOUT = 25`, `FORWARD_RETRY = 1`, `FORWARD_RETRY_WAIT = 30`, `proxy_for_run`, `_copy_session`.

- [x] **Step 1: Write the failing tests** (`ForwardFake` records `sends`, `attempts`, `fail`, `invites`, `dialogs`, `stop_after`):
  - pause then continue never re-sends a sent group;
  - a group refusing the post is marked `skipped` with its note while the others send;
  - `t.me/c/<id>` looks the channel up in the account's dialogs; a missing id is skipped by name;
  - expired invite is skipped while a valid invite and public names are sent;
  - revoked session halts the run, marks the account `reauth`, and continuing after re-login sends only the remaining groups;
  - a dropped connection waits and retries the same send once, then skips the group;
  - a finished round wipes rows, bumps the round and keeps sending;
  - stop ends a 150–180s wait within two seconds.

- [x] **Step 2: Run them, expect failure.**

- [x] **Step 3: Implement the loop** — copy the session to a temp folder, open the client through `proxy_for_run(slot)`, check authorization, shuffle pending rows each pass, send `caption\nlink` or just the link with `link_preview=True`, set `next_in = random.randint(150, 180)` after each send and wait in one-second steps so stop is immediate; at pass end call `forward_cycle` to wipe and rebuild a fresh round from the same list.
  - Errors: FloodWait halts with seconds in the reason; `UserBannedInChannel` stops and marks health `blocked`; revoked/auth errors stop and mark `reauth`; per-group `ChatWriteForbidden`/`ChatAdminRequired`/`ChannelPrivate`/`UserNotParticipant`/`ForwardSkip` and other failures mark `skipped` with a short Vietnamese note and continue; transient network errors (`OSError`, `asyncio.TimeoutError`, `errors.TimedOutError`, `errors.ServerError`) wait 30s, retry once, then skip.
  - `continue` ignores any pasted list and only walks remaining `pending` rows; `restart` with groups validates a new list, without groups re-queues the same list; `gap`/`retry_wait` are hidden test-only overrides.
  - `forward_saved()` offers accounts with a `.session` file and credentials, excluding `reauth` and dead health states, and includes the alias and proxy label.

- [x] **Step 4: Run them, expect PASS.** Full suite: 71 tests, OK.

- [x] **Step 5: Commit** — "Add forward backend: parse links, keep the queue, send with a pause".

---

### Task 5: HTTP route

**Files:**
- Modify: `login/control/server.py`
- Test: `tests/test_local.py` (`test_forward_queue_and_route`, run tests)

**Interfaces:**
- Produces: `POST /forward` accepting `{"do":"check"|"start"|"stop"|"continue"|"restart"|"status"|"clear"}` and returning the matching dict; `forward` added to the `/accounts` snapshot.

- [x] **Step 1: Write the failing test** — `POST /forward {"do":"status"}`; bad `do` returns 409 with a Vietnamese error; run tests start/stop through the route.

- [x] **Step 2: Run it, expect failure (404).**

- [x] **Step 3: Add the branch** next to `/proxy`, returning `{"ok": True, **self.backend.forward_start(data)}`; `Problem` maps to HTTP 409 `{"error": ...}`.

- [x] **Step 4: Run it, expect PASS.**

- [x] **Step 5: Commit** — part of the forward backend commit.

---

### Task 6: The FORWARD panel and Worker page

**Files:**
- Modify: `login/control/DEXTER-SESSION.html`, `cloudflare/dashboard.mjs`
- Test: `tests/web_actions.mjs`, `tests/check_layout.py`, `cloudflare/worker.test.mjs`

**Interfaces:**
- Consumes: `api()` helper, `data.forward` inside the `/accounts` snapshot, `#forward` view message.
- Produces: `#forwardPage` with `#forwardSlot`, `#forwardPost`, `#forwardText`, `#forwardList`, `#forwardCheck`, `#forwardStart`, `#forwardStop`, `#forwardRestart`, `#forwardClear`, `#forwardRowsList`, `#forwardReason`, `#forwardInvalidBox`.

- [x] **Step 1: Add panel DOM id assertions and a simulated-DOM flow** in `tests/web_actions.mjs`: after listing two accounts, the picker lists them; checking `@GiaDinh`, `https://t.me/ChoTot`, `rac`, `@GiaDinh` reports "2 nhóm hợp lệ, 1 dòng bỏ qua.", shows one invalid row, creates two queue rows, and enables **Bắt đầu**.

- [x] **Step 2: Run `check_web.py`, expect failure.**

- [x] **Step 3: Build the block** inside the panel `<main>`: CSS for `html[data-view=forward]`, a two-column top grid plus full-width blocks, the four numbered blocks (Tài khoản gửi, Bài viết, Nhóm nhận, Tiến độ), polling `data.forward` on every refresh for progress and countdown, and wiring buttons to `POST /forward` (`check`, `start`, `continue`, `restart`, `stop`, `clear`). `setView("forward")` switches `html[data-view]` and draws the FORWARD view. In `dashboard.mjs`, add `view === "forward"` to `panelPage()`'s un-hide condition, set its title, delete the old share-draft section and update the page description and overview shortcut.

- [x] **Step 4: Verify** `node --check cloudflare/dashboard.mjs`, `python tests/check_web.py` (runs `tests/web_actions.mjs`), `node --test cloudflare/worker.test.mjs` (13 tests), `python tests/check_browser.py`, and `python tests/check_layout.py` (now also asserts `#forwardPage` fills the frame and the account list hides).

- [x] **Step 5: Commit** — "Add the forward page".

---

### Task 7: Ship

- [x] Run the full suite and web/browser/layout checks; update the spec to match what was built.
- [x] Commit and push to GitHub.
- [x] Deploy the Worker with `npx.cmd wrangler@4 deploy`.
- [x] Download the EXE from the latest green release, verify `SHA256.txt`, install over `C:\Users\DEXTER\Downloads\DEXTER-WEB-CONTROL-FULL\DEXTER.exe`, restart with `--background`, confirm `/health`.
