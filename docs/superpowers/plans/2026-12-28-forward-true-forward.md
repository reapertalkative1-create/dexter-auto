# Forward a real forward — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every group in a forward cluster receives a real Telegram forward of the cluster's post, and a group that refuses the forward is skipped with a Vietnamese reason while the run moves on.

**Architecture:** The run resolves the source channel once after connecting, then each group gets `client.forward_messages(entity, post_id, source)` instead of a `send_message` carrying a hidden link. Refusals become `ForwardSkip` (existing mechanism: row `skipped`, loop continues). Phase 1 only swaps the send path; phase 2 stops treating "nobody in this pass received it" as a fatal stop.

**Tech Stack:** Python 3.12, Telethon (already used), SQLite, unittest + a fake Telegram client.

**Spec:** `docs/superpowers/specs/2026-12-28-forward-true-forward-design.md`

## Global Constraints

- UI text and user-facing reason strings are Vietnamese only.
- Never modify the `INIT`/`UI` blocks of `cloudflare/dashboard.mjs`.
- Never reuse removed DOM ids: `#importModal`, `#proxyModal`, `#proxyClose`, `#importClose`.
- No change to cluster storage shape: `id, slot, link, round, phase, reason`.
- Network faults: one retry (`FORWARD_RETRY = 1`, `FORWARD_RETRY_WAIT = 30`), then the group stays `pending`.
- Tests must run with `PYTHONPATH=login/control;monitor;tests` and the project venv.
- Commit messages are written to `.git/commit-msg.txt` as UTF-8 and committed with `git commit -F`.

## Review Focus

- A cluster whose source channel blocks forwarding: every group refused, run must not spin without the normal 150–180 s gap.
- An invite-link group (`key` starts with `invite:`) that refuses forwards must skip, not halt.
- A group already joined in an earlier round must still accept the forward (no double join attempt).
- A network drop mid-pass must leave exactly the affected group `pending` and the others `sent`.
- A post link pointing at a deleted post (source resolution fails) must be a clear Vietnamese error, not a silent zero-send loop.

---

## File Structure

- `login/control/backend.py` — send path (`_forward_one`), source resolution (new helper `_forward_source`), pass loop (`_forward_run`), dead hidden-link helpers (`_forward_body`, `_forward_utf16`, `FORWARD_BLANK`).
- `tests/test_local.py` — `ForwardFake` gains `forward_messages` and `forwards`/`forward_refusals` knobs; existing send assertions move to forwards.
- `tests/test_forward_clusters.py`, `tests/test_forward_rounds.py`, `tests/test_account_groups.py` — only if they assert on `texts`/`entities`.

---

## Phase 1 — real forward send path

### Task 1: Fake client speaks the forward API

**Files:**
- Modify: `tests/test_local.py` (`ForwardFake`, around line 85–150)

**Interfaces:**
- Consumes: existing `ForwardFake.reset`, `_strike`, `fail` dict.
- Produces:
  - `ForwardFake.forwards: list[tuple[object, int, object]]` — `(entity, post_id, from_peer)`.
  - `ForwardFake.forward_fail: dict[object, list[Exception|None]]` — per-entity refusal queue, popped before a forward.
  - `async def forward_messages(self, entity, message_ids, from_peer=None)` on `ForwardFake` (overrides `Fake`, which inherits Telethon's default and would hit the network).

- [ ] **Step 1: Add the recording attributes**

In `ForwardFake`, next to `sends`/`texts`/`entities`, add:
```python
forwards=[]        # (entity, post_id, from_peer) each successful forward carried
forward_fail={}    # entity -> list of exceptions for the next forwards (None = success)
```
and reset them in `reset()` alongside the others.

- [ ] **Step 2: Implement `forward_messages` on the fake**

```python
async def forward_messages(self,entity,message_ids,from_peer=None,**kw):
    ForwardFake.attempts.append(entity)
    try:
        queue=ForwardFake.forward_fail.get(entity)
        if queue:
            exc=queue.pop(0)
            if exc is not None:raise exc
        ForwardFake.sends.append(entity)
        ForwardFake.forwards.append((entity,message_ids,from_peer))
        return [SimpleNamespace(id=len(ForwardFake.sends))]
    finally:
        ForwardFake._strike()
```

Note: `sends` stays the "this group got the post" list so the existing assertions about delivered groups keep their meaning.

- [ ] **Step 3: Run the forward suites to see them still green**

Run: `$env:PYTHONPATH='login\control;monitor;tests'; .venv\Scripts\python.exe -m unittest tests.test_local -k forward 2>&1 | Select-Object -Last 5`
Expected: PASS — the fake now has the method, the backend still uses `send_message`.

- [ ] **Step 4: Commit**

```bash
git add tests/test_local.py
git commit -F .git\commit-msg.txt
```
Message: `test: fake client ghi nhận forward_messages`

---

### Task 2: Resolve the source channel once per run

**Files:**
- Modify: `login/control/backend.py` (new helper near `_post_error`, ~line 1612; used by `_forward_run` ~line 3234)

**Interfaces:**
- Consumes: `_post_link(link) -> "https://t.me/<channel>/<id>"`, existing `client.get_entity`, `forward_chat`.
- Produces:
  - `def _post_parts(link) -> tuple[str, int] | None` — `("vieclamonl_hrdevyn", 64)`, or `None` when the link is not a post.
  - `async def _forward_source(self, client, link)` on `Backend` — returns `(source_entity, post_id)`; raises `ForwardSkip("Không tìm thấy bài viết gốc. Kiểm tra lại link bài viết.")` when the channel or post cannot be read.

- [ ] **Step 1: Write the failing test for `_post_parts`**

In `tests/test_local.py`, next to other forward unit tests:
```python
def test_post_parts_reads_channel_and_id(self):
    import backend
    self.assertEqual(backend._post_parts("https://t.me/kenh/12"), ("kenh", 12))
    self.assertEqual(backend._post_parts("t.me/S/kenh/12"), ("kenh", 12))
    self.assertIsNone(backend._post_parts("https://t.me/kenh"))
    self.assertIsNone(backend._post_parts("https://t.me/+abc"))
```

- [ ] **Step 2: Run it, expect failure**

Run: `...python -m unittest tests.test_local -k post_parts`
Expected: FAIL — `AttributeError: module 'backend' has no attribute '_post_parts'`.

- [ ] **Step 3: Implement `_post_parts` and `_forward_source`**

`_post_parts` reuses `_post_link`:
```python
def _post_parts(link):
    """("channel", id) for a post link, or None when the link is not a post."""
    post = _post_link(link)
    if not post:
        return None
    name, _, number = post.rsplit("/", 2)[-2:]
    return name, int(number)
```
`_forward_source` resolves the channel and fetches the message id once:
```python
async def _forward_source(self, client, link):
    parts = _post_parts(link)
    if not parts:
        raise ForwardSkip("Link bài viết không hợp lệ.")
    name, post_id = parts
    try:
        source = await asyncio.wait_for(client.get_entity(name), FORWARD_TIMEOUT)
    except Exception as exc:
        raise ForwardSkip("Không mở được kênh nguồn của bài viết: " + _post_error(exc))
    return source, post_id
```
A missing post surfaces on the first real forward as an ordinary failure; resolving the message id eagerly is optional and deliberately left out (see spec "Left to the builder").

- [ ] **Step 4: Run the test, expect pass**

Run: `...python -m unittest tests.test_local -k post_parts`
Expected: PASS.

- [ ] **Step 5: Commit**

Message: `forward: tách channel/id của link bài viết`

---

### Task 3: Send each group a real forward

**Files:**
- Modify: `login/control/backend.py` (`_forward_run` ~3234, `_forward_one` ~3316, delete `_forward_body`/`_forward_utf16`/`FORWARD_BLANK`)
- Test: `tests/test_local.py`

**Interfaces:**
- Consumes: `_forward_source` (Task 2), `ForwardFake.forwards` (Task 1), `ForwardSkip`.
- Produces: `_forward_one(self, client, state, round_no, row, source)` where `source` is `(entity, post_id)`.

- [ ] **Step 1: Write the failing regression test**

```python
async def test_forward_sends_a_real_forward_not_a_link(self):
    # The post must arrive as a forward of the source channel, so Telegram can
    # print "Được chuyển tiếp từ ...". No hidden link, no visible text.
    round_no=await self.forward_queue(["@GiaDinh","@ChoTot"])
    ForwardFake.stop_after=3
    code,body=await self.request("/forward",{"do":"start","gap":[0,0],"retry_wait":0})
    self.assertEqual(code,202,body)
    await self.forward_finished()
    self.assertEqual(len(ForwardFake.forwards),2)
    for _entity,post_id,source in ForwardFake.forwards:
        self.assertEqual(post_id,12)
        self.assertEqual(getattr(source,"username",None),"kenh")
    self.assertEqual(ForwardFake.texts,[])
```

- [ ] **Step 2: Run it, expect failure**

Expected: FAIL — `forward_messages` never called, `texts` non-empty.

- [ ] **Step 3: Swap the send call**

In `_forward_one`, replace the body/entity pair and `send_message`:
```python
                entity = await asyncio.wait_for(
                    self._forward_chat(client, state["slot"], row["key"]), FORWARD_TIMEOUT)
                source, post_id = unit
                await asyncio.wait_for(
                    client.forward_messages(entity, post_id, source), FORWARD_TIMEOUT)
```
and in `_forward_run` resolve it after the auth check:
```python
        source = await self._forward_source(client, link)
        ...
                    result = await self._forward_one(client, state, round_no, row, source)
```

- [ ] **Step 4: Map refusals to a skip**

In `_forward_one`'s exception chain, before the generic retry branch:
```python
            except (errors.ChatForwardsRestrictedError, errors.ChatAdminRequiredError,
                    errors.ChannelPrivateError, errors.ChatWriteForbiddenError):
                return self._forward_skip(state, round_no, row,
                                          "Nhóm này không cho chuyển tiếp.")
```
`ForwardSkip` raised from `_forward_source` is already handled by the existing `except ForwardSkip` branch — but that branch sits inside `_forward_one`, so wrap the `_forward_run` call: if `_forward_source` raises, `_forward_halt(state, reason)` with the same Vietnamese text and return.

- [ ] **Step 5: Delete the hidden-link machinery**

Remove `FORWARD_BLANK`, `_forward_utf16`, `_forward_body` and the `MessageEntityTextUrl` import. `grep -rn "_forward_body\|FORWARD_BLANK\|_forward_utf16\|MessageEntityTextUrl" login tests` must print nothing.

- [ ] **Step 6: Update the existing assertions that read texts/entities**

Every `ForwardFake.texts`/`.entities` assertion on delivered groups is either deleted or replaced by a `forwards` assertion. Keep the counts and state assertions untouched.

- [ ] **Step 7: Run the whole suite**

Run: `$env:PYTHONIOENCODING='utf-8'; $env:PYTHONPATH='login\control;monitor;tests'; .venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py" 2>&1 | Select-Object -Last 6`
Expected: `OK (skipped=2)`.

- [ ] **Step 8: Commit**

Message: `forward: gửi bằng chuyển tiếp thật thay cho liên kết ẩn`

---

## Phase 2 — a pass that reaches nobody

### Task 4: Keep the cluster alive instead of halting

**Files:**
- Modify: `login/control/backend.py` (`_forward_run`, the `if passed == 0:` branch ~3282)
- Test: `tests/test_local.py`

**Interfaces:**
- Consumes: existing `forward_cycle`, `state["gap"]`, `_forward_wait`.
- Produces: no new names; the branch now waits and rebuilds.

- [ ] **Step 1: Write the failing test**

```python
async def test_forward_all_refused_round_waits_instead_of_halting(self):
    # A protected source channel refuses every forward. The cluster must not
    # die instantly; it waits the normal gap and tries a fresh round.
    round_no=await self.forward_queue(["@GiaDinh","@ChoTot"])
    ForwardFake.forward_fail={"giadinh":[errors.ChatForwardsRestrictedError(None)],
                              "chotot":[errors.ChatForwardsRestrictedError(None)]}
    ForwardFake.stop_after=2
    code,body=await self.request("/forward",{"do":"start","gap":[0,0],"retry_wait":0})
    self.assertEqual(code,202,body)
    await self.forward_finished()
    rows=self.forward_states(round_no)
    self.assertEqual({r["state"] for r in rows.values()},{"skipped"})
    self.assertIn("không cho chuyển tiếp",rows["username:giadinh"]["note"])
    self.assertEqual(self.b.forward_restore()["phase"],"paused")
```

- [ ] **Step 2: Run it, expect failure**

Expected: FAIL — current code halts with "Mất kết nối tới Telegram…" before the second attempt.

- [ ] **Step 3: Replace the halt with a wait-then-rebuild**

```python
                if passed == 0:
                    # Nobody took the post this pass: usually the source channel
                    # blocks forwarding. Wait the normal gap and rebuild rather
                    # than hammering Telegram or killing the cluster.
                    wait = state.get("gap") or FORWARD_GAP
                    state["next_in"] = random.randint(*wait)
                    self.notice_tab="forward"
                    self.notice = ("Không nhóm nào nhận được bài ở vòng này. "
                                   f"Thử lại sau {state['next_in']} giây.")
                    await self._forward_wait(state, state["next_in"])
                    if not state["running"]:
                        return
                    self.forward_cycle(cid)
                    state["sent"] = 0
                    state["failed"] = 0
                    state["retried"] = 0
                    state["round"] = self.forward_runs[cid]["round"]
                    continue
```

- [ ] **Step 4: Run the forward suites**

Run: `...python -m unittest tests.test_local -k forward`, then `...python -m unittest tests.test_forward_clusters tests.test_forward_rounds`
Expected: PASS.

- [ ] **Step 5: Full suite + gates**

Run: full unittest discover; then `tests\check_web.py`, `tests\check_layout.py`, `tests\check_browser.py`, `tests\check_desktop.py`; then `node --test cloudflare/`.
Expected: `OK (skipped=2)`, four gates exit 0, Cloudflare tests 123 pass.

- [ ] **Step 6: Commit**

Message: `forward: vòng không gửi được nhóm nào thì chờ rồi thử lại`

---

## Verification after the branch

- Real run with one cluster of 2–3 real groups, gap left at the real 150–180 s.
- Check in one receiving group: the first line reads "Được chuyển tiếp từ …".
- Check a group that is not joined or refuses forwards: its row is `skipped` with a Vietnamese reason while other groups still receive the post.
