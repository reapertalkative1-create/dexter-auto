# Forward: one cluster, many accounts (sessions) — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A forward cluster is one post plus one group list shared by several accounts; each account runs its own independent queue, round and countdown inside that cluster.

**Architecture:** Split the storage into `forward_clusters` (post + list owner) and `forward_sessions` (one account, its round, phase, reason). Runs key on session id, so the existing `_forward_run` loop keeps its shape and independence. A cluster's view aggregates its sessions. The panel shows one card per cluster with a per-account table inside.

**Tech Stack:** Python 3 asyncio + Telethon, sqlite3, vanilla JS panel (`login/control/DEXTER-SESSION.html`), unittest.

**Spec:** `docs/superpowers/specs/2026-12-29-forward-multi-session-design.md` (approved in conversation; write it first, Task 0).

## Global Constraints

- UI text, reasons and reports are Vietnamese only.
- Sent messages stay a bare forward: no URL text, no caption (unchanged by this work).
- Tests use `tempfile.TemporaryDirectory()` and free ports; never touch the real profile or DB.
- Do not touch `INIT`/`UI` sections of `cloudflare/dashboard.mjs`; do not reuse removed DOM ids `#importModal`, `#proxyModal`, `#proxyClose`, `#importClose`.
- POST `/forward` keeps accepting only `start`, `stop`, `status`, `check`, `remove`, `clear` (no resume/restart verbs).
- FloodWait hold semantics stay exactly as today, per session: hold, keep rows, auto-resume the same group.
- One account belongs to at most one session, in at most one cluster.
- Gates that must pass before commit: `python -m unittest discover -s tests`, `python tests/check_web.py`, `python tests/check_layout.py`, `python tests/check_browser.py`, `python tests/check_desktop.py`, `node --test cloudflare/`.

## Review Focus

1. A session hitting FloodWait while its sibling sessions keep sending — the cluster card must not show one countdown for all of them.
2. Stopping one account inside a cluster while others run — only that session's rows hold progress.
3. A session whose account is banned mid-round — that session pauses with its reason; siblings unaffected, cluster stays "running" while any session runs.
4. Legacy single-account clusters (real DB has 5, sharing one post and list) — must appear as one cluster with 5 sessions and keep each session's sent/skipped counts.
5. A cluster whose every session is paused or done — card must say so instead of spinning a countdown.

---

### Task 0: Spec file

**Files:**
- Create: `docs/superpowers/specs/2026-12-29-forward-multi-session-design.md`

**Interfaces:**
- Produces: the document every later task argues from.

- [ ] **Step 1: Write the spec** from the approved design in this conversation: intent (5 accounts on one list is the real use), data model (`forward_clusters`, `forward_sessions`, `forward_group.session`), behaviour (cluster-level start/stop, per-session stop, per-session FloodWait, per-session round rebuild), UI (one card, per-account table), migration (group old clusters by identical `link` + identical group key set), non-goals (no group splitting between accounts; every account sends the whole list).
- [ ] **Step 2: Commit** `docs/superpowers/specs/2026-12-29-forward-multi-session-design.md` alone.

---

### Task 1: Storage — sessions table and cluster rows

**Files:**
- Modify: `login/control/backend.py` (schema block near `forward_clusters` creation, ~line 1794; helpers ~1855–1935)
- Test: `tests/test_forward_sessions.py` (create)

**Interfaces:**
- Consumes: existing `Backend(folder)`, `forward_links(text)`.
- Produces:
  - `Backend.forward_clusters() -> list[int]` (cluster ids, unchanged shape)
  - `Backend.forward_sessions(cluster) -> list[dict]` with keys `id, cluster, slot, round, phase, reason`
  - `Backend.forward_add(slots: list[int], link: str, items: list[dict]) -> int` (cluster id)
  - `Backend.forward_session_add(cluster, slot) -> int` (session id, fresh round with the cluster's list)
  - `Backend.forward_remove(cid)` deletes the cluster, its sessions and their rounds

- [ ] **Step 1: Write the failing test**

```python
def test_a_cluster_holds_several_sessions_each_with_its_own_round(self):
    cid = self.b.forward_add([1, 2, 3], "https://t.me/kenh/12",
                             self.b.forward_links("https://t.me/nhoma\nhttps://t.me/nhomb"))
    sessions = self.b.forward_sessions(cid)
    self.assertEqual([1, 2, 3], [s["slot"] for s in sessions])
    self.assertEqual(3, len({s["round"] for s in sessions}))
    for s in sessions:
        self.assertEqual({"username:nhoma", "username:nhomb"},
                         {r["key"] for r in self.b.forward_rows(s["round"])})
```

- [ ] **Step 2: Run it, watch it fail** on `forward_sessions` missing.

- [ ] **Step 3: Implement** the two tables and the helpers. `forward_clusters(id, link, created)`; `forward_sessions(id, cluster, slot, round, phase, reason)` with `UNIQUE(slot)`; `forward_group` gains `session INTEGER` in place of `round` as the owner column. Keep `forward_rows(round_no)` as-is and add `forward_rows_of(session)`.

- [ ] **Step 4: Run the test, watch it pass.**

- [ ] **Step 5: Commit.**

---

### Task 2: Migration of real rows

**Files:**
- Modify: `login/control/backend.py` (init block, after table creation)
- Test: `tests/test_forward_sessions.py`

**Interfaces:**
- Produces: `Backend.forward_migrate()` — idempotent, runs at startup when an old-shaped `forward_clusters` is found.

- [ ] **Step 1: Write the failing test** — seed an old-shaped DB with 5 clusters sharing a link and list, one with `done=2`, then construct `Backend(folder)` and assert one cluster with 5 sessions and the same per-slot sent counts.

- [ ] **Step 2: Run it, watch it fail** (still 5 clusters).

- [ ] **Step 3: Implement** the migration: group clusters by `(link, frozenset(group keys))`, keep the lowest id as the cluster, insert one session per old cluster with its old round, rewrite `forward_group.session`.

- [ ] **Step 4: Run the test, watch it pass.** Also assert running it twice changes nothing.

- [ ] **Step 5: Commit.**

---

### Task 3: Run loop keyed by session

**Files:**
- Modify: `login/control/backend.py` (`_forward_begin`, `_forward_run`, `_forward_one`, `_forward_hold`, `forward_stop`, `forward_cycle`, `forward_status`, `forward_cluster`)
- Test: `tests/test_forward_sessions.py`, `tests/test_forward_clusters.py` (update), `tests/test_local.py` (update)

**Interfaces:**
- Produces:
  - internal ids become session ids: `forward_runs[sid]`, `forward_tasks[sid]`
  - `_forward_begin(cid, sid=None, gap=None, retry_wait=None)` — `sid=None` starts every session of the cluster
  - `forward_stop(cid=None, sid=None)` — `sid` stops one session; neither stops everything of the cluster or of all clusters
  - `forward_cluster(cid)` returns the cluster view with `sessions: [...]`, aggregate `done/pending/skipped/total/running`, and per-session fields unchanged inside each element

- [ ] **Step 1: Write failing tests**: two sessions of one cluster both send; `done` per session independent; FloodWait on session A leaves B sending; `forward_stop(sid=B)` leaves A running.

- [ ] **Step 2: Run, watch fail.**

- [ ] **Step 3: Implement**, keeping `_forward_one` and `_forward_hold` untouched except for reading `state["session"]` instead of `state["id"]` when marking rows.

- [ ] **Step 4: Run new tests plus `tests/test_forward_clusters.py` and `tests/test_local.py`; fix the old tests' expectations to session ids.**

- [ ] **Step 5: Commit.**

---

### Task 4: `/forward` payload

**Files:**
- Modify: `login/control/backend.py` (`forward_start`, `forward_check`, `_forward_pick`)
- Test: `tests/test_local.py`

**Interfaces:**
- Produces: `start` accepts `id` (cluster) and optional `session`; `stop` accepts `id` and optional `session`; `check` with several `slots` creates one cluster.

- [ ] **Step 1: Failing test**: `POST /forward {"do":"check","slots":[1,2],"link":...,"groups":...}` yields one cluster with two sessions; `{"do":"start","id":cid,"session":s2}` leaves `s1` not running.
- [ ] **Step 2: Run, watch fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run, watch pass.**
- [ ] **Step 5: Commit.**

---

### Task 5: Panel — cluster card with account table

**Files:**
- Modify: `login/control/DEXTER-SESSION.html` (`drawForwardClusters`, `openForwardView`, `drawForward`, form note text)
- Test: `tests/web_actions.mjs`, `tests/check_layout.py` (seed rows updated to the new tables)

**Interfaces:**
- Consumes: cluster view `{id, link, sessions:[{id,slot,done,total,skipped,pending,phase,running,hold,next_in,reason}], done,total,skipped,running,phase}`
- Produces: card text `Cụm #N · K tài khoản`, meta `X/Y nhóm · h phiên đang gửi · n chờ Telegram · m tạm dừng`, one row per session in the detail dialog with its own Dừng button.

- [ ] **Step 1: Failing test** in `web_actions.mjs`: seeded cluster with two sessions renders one card containing "2 tài khoản", two `.fw-session` rows, and each row's clock.
- [ ] **Step 2: Run `node tests/web_actions.mjs`, watch fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run `web_actions.mjs` and `check_layout.py`, watch pass.**
- [ ] **Step 5: Commit.**

---

### Task 6: Docs and full gates

**Files:**
- Modify: `docs/superpowers/specs/2026-12-28-forward-true-forward-design.md` (pointer to the new spec), `README.md` if it describes clusters.

- [ ] **Step 1: Update wording.**
- [ ] **Step 2: Run every gate** (`unittest discover`, `check_web`, `check_layout`, `check_browser`, `check_desktop`, `node --test cloudflare/`); all green.
- [ ] **Step 3: Commit.**

---

## Verification

- `python -m unittest discover -s tests` → all pass.
- `python tests/check_layout.py`, `check_web.py`, `check_browser.py`, `check_desktop.py` → pass.
- `node --test cloudflare/*.test.mjs` → all pass.
- Real DB copy: after migration, one cluster with 5 sessions showing 7/5/9/11/7 sent — matching today's numbers.
