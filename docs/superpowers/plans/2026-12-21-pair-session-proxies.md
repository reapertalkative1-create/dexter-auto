# Pair Sessions With Proxies Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let a session import carry its own proxy, so each account's very first login already goes out through the proxy meant for it.

**Architecture:** Proxies gain an optional name (`acc01|socks5://host:port`), the backend gains a read-only `plan` action that pairs file names with proxy names, and `import_many` binds each proxy before the session is opened. The web panel shows the pairing table inside the existing import dialog.

**Tech Stack:** Python 3.12 stdlib + aiohttp-free custom HTTP server, Telethon, SQLite, vanilla DOM in one HTML file, Node + Playwright for browser checks, Node `vm` fake DOM for the unit-level web test.

**Spec:** `docs/superpowers/specs/2026-12-21-pair-session-proxies-design.md`

## Global Constraints

- Only `.session` files are accepted; never `tdata`.
- A re-imported account must reuse its slot (matched by `key_id`), never overwrite a live session.
- There is no `/resume` endpoint. A paused account resumes through its primary button.
- Health checks never auto-delete an account.
- Proxy passwords are DPAPI-encrypted and never echoed back to the panel.
- `direct` mode (`Mạng nhà`) wins: a saved binding is kept but `proxy_for_run` returns `None`.
- A dead proxy must warn by name and fall back to the home network; it must never block an operation.
- Never call `time.sleep()` inside `async def`; use `await asyncio.sleep()`.
- Import chunks are `IMPORT_BATCH` files each; pairing state must survive across chunks.
- Copy is Vietnamese, matching the existing panel wording.

## Review Focus

- A `proxy.txt` line whose name contains `|` or whose password contains `:` — the split must keep the password intact and not reject a usable proxy.
- Two files whose names map to one proxy name (`acc01.session` and `acc01.session.bak`) — the panel must say so instead of silently binding one.
- A file that fails to import after a proxy was bound — the binding must not linger on that slot.
- `direct` mode with full bindings — the account list says `Mạng nhà` and the login goes direct.
- More than 200 files in one import — the pairing table and chunked upload must stay correct.

---

### Task 1: Named proxies in `proxy.txt`

**Files:**
- Modify: `login/control/backend.py` (`parse_proxies`, `Registry.proxy_add`, `Registry.proxy_rows`, `Backend.proxy_import`)
- Test: `tests/test_local.py`

**Interfaces:**
- Produces: `parse_proxies(text) -> (rows, errors)` where each row is `(kind, host, port, user, password, name)` with `name: str` empty when the line had no prefix.
- Produces: `Registry.proxy_add(items)` accepting 6-tuples `(kind, host, port, user, password, name)`.
- Produces: `Registry.proxy_rows()` rows carrying `name`.

- [ ] **Step 1: Write the failing test**

```python
def test_named_proxy_lines_keep_their_name(self):
    from backend import parse_proxies
    rows, errors = parse_proxies(
        "acc01|socks5://1.2.3.4:1080\n"
        "@user02|socks5://me:pa:ss@5.6.7.8:1080\n"
        "socks5://9.9.9.9:1080\n")
    self.assertEqual(errors, [])
    self.assertEqual([r[5] for r in rows], ["acc01", "@user02", ""])
    # The password keeps its colon; only the first "|" splits the name.
    self.assertEqual(rows[1][4], "pa:ss")
    self.assertEqual(rows[1][1], "5.6.7.8")

def test_proxy_names_survive_import(self):
    # proxy_import stores the name and proxy_rows returns it.
    ...
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests.test_local.Local.test_named_proxy_lines_keep_their_name`
Expected: FAIL — rows have 5 items, `r[5]` raises `IndexError`.

- [ ] **Step 3: Implement**

Split the optional name before the scheme is parsed:

```python
def parse_proxies(text):
    rows, errors = [], []
    for number, line in enumerate(text.splitlines(), 1):
        text_line = line.strip()
        name = ""
        # A leading "name|" labels the proxy so a session file can be paired with
        # it. "|" never appears in a proxy URL, so this cannot eat a password.
        if "|" in text_line and not text_line.startswith("#"):
            head, _, rest = text_line.partition("|")
            if head and not head.startswith("/") and "://" not in head:
                name, text_line = head, rest
        found = parse_proxy(text_line)
        if found:
            rows.append((*found, name[:40]))
        elif text_line and not text_line.startswith("#"):
            errors.append((number, "Không đọc được dòng proxy này."))
    return rows, errors
```

Add `name TEXT NOT NULL DEFAULT ''` to the `ALTER TABLE` loop for `proxies`, include `name` in the `proxy_add` insert and in the `proxy_rows` select.

- [ ] **Step 4: Run tests**

Run: `python -m unittest tests.test_local`
Expected: `Ran 53 tests ... OK` (51 existing + 2 new).

- [ ] **Step 5: Commit**

```bash
git add login/control/backend.py tests/test_local.py
git commit -m "Let proxy.txt lines carry a name"
```

---

### Task 2: The pairing plan

**Files:**
- Modify: `login/control/backend.py` (`Backend.proxy_plan`, dispatch in `Backend.handle` or `server.py` `/proxy`)
- Test: `tests/test_local.py`

**Interfaces:**
- Consumes: `parse_proxies` 6-tuples from Task 1.
- Produces: `Backend.proxy_plan(data) -> dict` with
  `{"items": [{"file": str, "name": str, "proxy": str|None, "proxy_id": int,
  "how": "name"|"order"|"username"|"none", "reason": str}], "unreadable": [...],
  "pool": {"read": int, "named": int}}`.
- Produces: `do: "plan"` on `POST /proxy`, returning that dict.

- [ ] **Step 1: Write the failing test**

```python
async def test_plan_pairs_sessions_with_named_proxies(self):
    await self.config()
    res = await self.post("/proxy", {"do": "plan",
        "files": ["acc01.session", "acc02.session", "zzz.session"],
        "proxy_text": "acc01|socks5://1.2.3.4:1080\nacc02|socks5://5.6.7.8:1080\n"})
    pairs = {i["name"]: i for i in res["items"]}
    self.assertEqual(pairs["acc01"]["how"], "name")
    self.assertEqual(pairs["acc01"]["proxy"], "socks5://1.2.3.4:1080")
    self.assertEqual(pairs["zzz"]["how"], "none")
    self.assertIsNone(pairs["zzz"]["proxy"])

async def test_plan_falls_back_to_order_when_no_names(self):
    # Two unnamed proxies for three files: the first two pair, the third is blank.
    ...

async def test_plan_says_when_two_files_want_one_proxy(self):
    # Both acc01.session and acc01.session.bak map to acc01 -> reason mentions it.
    ...
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests.test_local.Local.test_plan_pairs_sessions_with_named_proxies`
Expected: FAIL — `Problem: Không rõ thao tác proxy.`

- [ ] **Step 3: Implement `proxy_plan`**

Rules, in order per file: exact name match (`stem == name`), else `@username` name match (`stem == name.lstrip("@")`), else positional when no proxy has a name, else `none`. Set `reason` only for `none` and for the duplicate case ("Hai tệp cùng khớp proxy acc01."). Write nothing to the database: resolve `proxy_id` against the stored pool, or `0` when the proxy would be new.

- [ ] **Step 4: Run tests**

Run: `python -m unittest tests.test_local`
Expected: `OK`.

- [ ] **Step 5: Commit**

```bash
git add login/control/backend.py tests/test_local.py
git commit -m "Pair session files with proxies before importing"
```

---

### Task 3: Bind before the first login

**Files:**
- Modify: `login/control/backend.py` (`Backend.import_many`, `Backend.import_session`, `Backend.run`)
- Test: `tests/test_local.py`

**Interfaces:**
- Consumes: `Registry.proxy_bind(slot, pid)` (exists), `Backend.proxy_pick(slot)` (exists).
- Produces: `import_many` items accept `proxy_id: int` and `proxy: str` (raw line).
- Produces: `import_session` returns the slot and binds before `start("import", n)`.

- [ ] **Step 1: Write the failing test**

```python
async def test_imported_session_uses_its_own_proxy_first(self):
    await self.config()
    await self.post("/proxy", {"do": "import", "text": "acc01|socks5://1.2.3.4:1080"})
    # Fake records the proxy handed to it for every connection.
    before = len(Fake.opened_proxy)
    await self.post("/import", {"first": True, "total": 1, "files": [
        {"name": "acc01.session",
         "content": base64.b64encode(b64decode(session_b64(1))).decode(),
         "proxy": "socks5://1.2.3.4:1080"}]})
    await self.finish()
    used = [p for p in Fake.opened_proxy[before:] if p]
    self.assertTrue(used, "the first login did not go through a proxy")
    self.assertIn("1.2.3.4", used[0])

async def test_failed_import_does_not_keep_a_binding(self):
    # A broken file with a proxy leaves no binding on that slot.
    ...

async def test_direct_mode_ignores_bindings(self):
    # Bindings exist, mode is direct -> proxy_for_run returns None.
    ...
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests.test_local.Local.test_imported_session_uses_its_own_proxy_first`
Expected: FAIL — `used` is empty, the import logged in over the home network.

- [ ] **Step 3: Implement**

In `import_many`, resolve the item's proxy to an id before calling `import_session` (adding it to the pool when it is a raw line not yet stored). In `import_session`, take `proxy_id` from `data` and call `self.registry.proxy_bind(n, proxy_id)` after the slot is chosen and before `self.start("import", n)`; on any exception after binding, `proxy_bind(n, 0)`. Record `how` in the result row. Leave `run()` untouched: it already asks `proxy_for_run(n)`, so a binding made first is used.

- [ ] **Step 4: Run tests**

Run: `python -m unittest tests.test_local`
Expected: `OK`, including the three new tests.

- [ ] **Step 5: Commit**

```bash
git add login/control/backend.py tests/test_local.py
git commit -m "Give an imported session its proxy before it logs in"
```

---

### Task 4: Show the pairing in the import dialog

**Files:**
- Modify: `login/control/DEXTER-SESSION.html` (import dialog markup, `openImport`, `$("importForm").onsubmit`)
- Test: `tests/web_actions.mjs`

**Interfaces:**
- Consumes: `do: "plan"` from Task 2, `proxy_id`/`proxy` on import items from Task 3.
- Produces: elements `#proxyPairFile`, `#pairTable`, `#pairGo`, `#pairSplit`, `#pairClear`.

- [ ] **Step 1: Write the failing test**

```js
// In the import dialog: picking a proxy.txt and pressing "Xem trước cặp" fills
// the table, and an edited row is marked as manual.
$("proxyPairFile").onchange?.();
await $("pairGo").onclick();
await until(()=>$("pairTable").children.length===2);
assert.equal($("pairTable").children[0].dataset.how,"name");
$("pairTable").children[0].querySelector("select").value="";
$("pairTable").children[0].querySelector("select").onchange();
assert.equal($("pairTable").children[0].dataset.how,"manual");
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python tests/check_web.py`
Expected: FAIL — `$("partyPairFile")` is undefined / table has no children.

- [ ] **Step 3: Implement**

Add to the import dialog: an optional `proxy.txt` input, a *Xem trước cặp* button, a `#pairTable` list, and *Chia đều* / *Bỏ ghép tất cả*. Each row is `file name | <select> | status`. Selecting a proxy marks the row `data-how="manual"`. On submit, send `proxy` (the raw line) with each file and keep the row's result line as today. Show a summary line `"12 tệp, 9 đã có proxy, 3 để trống"`.

- [ ] **Step 4: Run tests**

Run: `python tests/check_web.py`
Expected: `PASS: ...`

- [ ] **Step 5: Commit**

```bash
git add login/control/DEXTER-SESSION.html tests/web_actions.mjs
git commit -m "Show the session and proxy pairing before importing"
```

---

### Task 5: Show the bound proxy on each account row

**Files:**
- Modify: `login/control/backend.py` (`Backend.snapshot`), `login/control/DEXTER-SESSION.html` (row builder)
- Test: `tests/test_local.py`, `tests/check_layout.py`

**Interfaces:**
- Consumes: `Registry.proxy_bindings()`, `proxy_label(row)`, `proxy_mode()`.
- Produces: `snapshot()["accounts"][i]["proxy"]` as a label string, empty when unbound.

- [ ] **Step 1: Write the failing test**

```python
async def test_account_row_names_its_proxy(self):
    await self.config()
    await self.post("/proxy", {"do": "import", "text": "socks5://1.2.3.4:1080"})
    ...
    self.assertEqual(row["proxy"], "socks5://1.2.3.4:1080")

async def test_direct_mode_labels_the_row_home_network(self):
    # Mode direct -> the row still reports its binding, the panel prints "Mạng nhà".
    ...
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests.test_local.Local.test_account_row_names_its_proxy`
Expected: FAIL — `KeyError: 'proxy'`.

- [ ] **Step 3: Implement**

In `snapshot`, build `bindings = self.registry.proxy_bindings()` and `labels = {row["id"]: proxy_label(row) for row in self.registry.proxy_rows()}` once per call, then set `row["proxy"] = labels.get(bindings.get(n, 0), "")`. In the row builder, under the `@username · #slot` line, append `add("small", r.proxy ? "Proxy " + r.proxy : "Mạng nhà")` only when the account is configured.

- [ ] **Step 4: Run tests**

Run: `python -m unittest tests.test_local` then `python tests/check_layout.py`
Expected: `OK`, then `PASS layout`.

- [ ] **Step 5: Commit**

```bash
git add login/control/backend.py login/control/DEXTER-SESSION.html tests/test_local.py
git commit -m "Name each account's proxy under its name"
```

---

### Task 6: Whole-suite verification and install

**Files:** none (verification only)

- [ ] **Step 1: Run the unit suite**

Run: `python -m unittest tests.test_local`
Expected: `Ran 58 tests ... OK`.

- [ ] **Step 2: Run the web and browser checks**

Run: `python tests/check_web.py`, `python tests/check_browser.py`, `python tests/check_layout.py`
Expected: one `PASS:` line each.

- [ ] **Step 3: Push and wait for CI**

Run: `git push origin main`, then poll the three workflows for the new SHA.
Expected: `DEXTER tests=completed/success`, `Build DEXTER Windows EXE=completed/success`, `DEXTER full administration package=completed/success`.

- [ ] **Step 4: Install the build only when the hash matches**

Download `desktop-latest/DEXTER.exe`, compare its SHA-256 with the release `digest`, copy only on a match, start with `--background`, and confirm `/health` answers.

- [ ] **Step 5: Confirm on the running app**

Fetch `/desktop/panel` and assert the pairing input, the table and the per-row proxy label are present.
