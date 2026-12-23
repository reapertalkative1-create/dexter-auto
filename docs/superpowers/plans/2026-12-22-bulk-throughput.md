# Kế hoạch triển khai: thông lượng hàng loạt 15.000 phiên (giai đoạn 1 — Python)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** DEXTER nhập 15.000 tệp `.session` có đăng nhập xác minh, kiểm tra 15.000 proxy và chạy hàng loạt 15.000 tài khoản qua hàng đợi có trần, không chặn giao diện và không tăng RAM tuyến tính.

**Architecture:** Giữ một tiến trình, một event loop. Ba thay đổi: (1) thêm pool nhập riêng chạy login song song, tách khỏi `self.job` của đăng nhập tay; (2) các ngưỡng worker rời khỏi hằng số cứng, đọc từ `app.cfg` toàn cục; (3) ghi cơ sở dữ liệu theo lô và bộ nhớ đệm snapshot để panel không dựng lại hàng chục nghìn dòng mỗi lần poll.

**Tech Stack:** Python 3.12, asyncio, Telethon, SQLite (WAL), PyInstaller 6.12.0, `unittest`.

**Spec:** `docs/superpowers/specs/2026-12-22-bulk-throughput-design.md`

## Global Constraints

- Giai đoạn này **không** có Rust. Mọi phần Rust trong spec để giai đoạn 2; kế hoạch không được tạo `native/`, không đụng `read_workers` vào Rust.
- `INIT` và `UI` của `cloudflare/dashboard.mjs` không được đổi một byte.
- Panel `login/control/DEXTER-SESSION.html` chỉ được sửa đúng hai chỗ: hằng `importMax` và câu mô tả "tối đa 1000 tệp".
- `read_config(path)` giữ nguyên chữ ký và hành vi: trả `(number, key)` hoặc `None`. Tệp `app.cfg` cũ chỉ có hai trường phải đọc được y như trước.
- Giá trị mặc định worker: `proxy=400`, `health=60`, `bulk=200`, `spambot=40`, `import=50`. Trần cứng: `800 / 200 / 500 / 100 / 200`.
- Mọi thông báo người dùng thấy phải bằng tiếng Việt, đúng giọng hiện có của `backend.py`.
- Test không được đọc/ghi `%LOCALAPPDATA%\DexterLogin`; mọi thứ chạy trong `tempfile.TemporaryDirectory()`.
- Port `18769` phải trống trước khi chạy `check_browser.py` / `check_web.py`; `DEXTER.exe` đang chạy nền phải dừng trước.
- Lệnh test chuẩn (dùng venv đã có):
  `$env:PYTHONPATH="C:\Users\DEXTER\AppData\Local\Temp\opencode\dexter-py"; $env:PYTHONIOENCODING="utf-8"; & "C:\Users\DEXTER\AppData\Local\Temp\opencode\dexter-venv\Scripts\python.exe" -m unittest discover -s tests -p "test_*.py" -v`

## Review Focus

Năm chỗ spec không nói mà người dùng thật sẽ gặp, mỗi chỗ có test ở task tương ứng:

1. **`app.cfg` cũ chỉ có hai trường** vẫn phải nạp được và giữ nguyên API đã lưu; lưu API mới không được xoá các token `workers.*` đã có. (Task 1)
2. **Huỷ lượt nhập giữa lúc 50 worker đang chạy** phải dừng sạch, không để task mồ côi làm event loop treo lúc thoát. (Task 6)
3. **Panel gửi 15.000 tệp nhưng chia lô 200** — lô cuối nhỏ hơn, và `total` khai báo lớn hơn số tệp thật phải không làm tiến độ vượt 100% hay treo ở `running`. (Task 5)
4. **Một slot vừa được nhập đang chờ login, rồi người dùng bấm thao tác trên chính slot đó** — phải báo "đang xử lý" chứ không tạo hai client cùng mở một tệp. (Task 5)
5. **`app.cfg` có giá trị worker rác** (`workers.proxy=abc`, `=0`, `=99999`) phải rơi về mặc định hoặc bị kẹp trần, không được làm backend chết lúc khởi động. (Task 1)

---

### Task 1: Ngưỡng worker đọc từ `app.cfg`

**Files:**
- Modify: `login/control/backend.py` (hằng số đầu tệp, `read_config` khu vực, `Backend.__init__`, hai chỗ `atomic(self.folder/"app.cfg", ...)`)
- Test: `tests/test_workers.py` (tạo mới)

**Interfaces:**
- Consumes: không có.
- Produces:
  - `WORKER_KEYS: tuple[str, ...] = ("proxy", "health", "bulk", "spambot", "import")`
  - `WORKER_DEFAULTS: dict[str, int]`
  - `WORKER_LIMITS: dict[str, int]`
  - `read_workers(path: Path) -> dict[str, int]` — chỉ trả các khoá hợp lệ đã có trong tệp
  - `resolve_workers(raw: dict[str, int]) -> dict[str, int]` — đủ 5 khoá, đã kẹp trần
  - `write_config(path: Path, cfg: tuple, workers: dict[str, int]) -> None`
  - `Backend.worker(name: str) -> int`
  - `Backend.workers: dict[str, int]`

- [ ] **Step 1: Viết test thất bại**

```python
# tests/test_workers.py
import sys, tempfile, unittest
from pathlib import Path
root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root / "login" / "control")]
from backend import read_config, read_workers, resolve_workers, write_config

class Workers(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "app.cfg"

    def tearDown(self):
        self.tmp.cleanup()

    def test_old_two_field_file_still_reads(self):
        self.path.write_bytes(b"12345 abcdef0123456789")
        self.assertEqual(read_config(self.path), (12345, "abcdef0123456789"))
        self.assertEqual(read_workers(self.path), {})

    def test_worker_tokens_are_read_and_old_fields_untouched(self):
        self.path.write_bytes(b"12345 abcdef0123456789 workers.proxy=250 workers.bulk=120")
        self.assertEqual(read_config(self.path), (12345, "abcdef0123456789"))
        self.assertEqual(read_workers(self.path), {"proxy": 250, "bulk": 120})

    def test_garbage_worker_values_fall_back(self):
        self.path.write_bytes(b"12345 abcdef0123456789 workers.proxy=abc workers.bulk=0"
                              b" workers.health=99999 workers.spambot=-4")
        self.assertEqual(resolve_workers(read_workers(self.path)),
                         {"proxy": 400, "health": 200, "bulk": 200, "spambot": 40, "import": 50})

    def test_saving_config_keeps_worker_tokens(self):
        self.path.write_bytes(b"12345 abcdef0123456789 workers.proxy=250")
        write_config(self.path, (22222, "ffffffffffffffff"), read_workers(self.path))
        self.assertEqual(read_config(self.path), (22222, "ffffffffffffffff"))
        self.assertEqual(read_workers(self.path), {"proxy": 250})
```

- [ ] **Step 2: Chạy test cho chắc là nó hỏng**

Run: `python -m unittest tests.test_workers -v` (với `PYTHONPATH` như Global Constraints)
Expected: FAIL — `ImportError: cannot import name 'read_workers'`

- [ ] **Step 3: Cài đặt trong `login/control/backend.py`**

Thêm ngay sau `PROXY_TYPES` (khu hằng số đầu tệp): `WORKER_KEYS`, `WORKER_DEFAULTS`, `WORKER_LIMITS` với đúng các giá trị ở Global Constraints. `read_workers` đọc cùng tệp bằng `split()`, bỏ hai token đầu, nhận token dạng `workers.<key>=<int>`, bỏ khoá lạ và giá trị không phải số; chỉ hàm này không ném lỗi với mọi nội dung tệp. `resolve_workers` điền mặc định rồi kẹp vào `WORKER_LIMITS`, giá trị `<= 0` coi như mặc định. `write_config` ghi `f"{cfg[0]} {cfg[1]}"` cộng các token `workers.<key>=<value>` đã sắp theo `WORKER_KEYS` rồi gọi `atomic(...)`. Thay hai chỗ `atomic(self.folder/"app.cfg", ...)` (dòng ~1000 và ~2128) bằng `write_config(...)`. Trong `Backend.__init__`, sau `self.config=read_config(...)`, đặt `self.workers=resolve_workers(read_workers(folder/"app.cfg"))` và thêm `def worker(self,name): return self.workers.get(name, WORKER_DEFAULTS.get(name, 1))`.

- [ ] **Step 4: Chạy test cho chắc là nó qua**

Run: `python -m unittest tests.test_workers -v`
Expected: PASS, 4 test

- [ ] **Step 5: Commit**

```bash
git add tests/test_workers.py login/control/backend.py
git commit -m "read worker concurrency from app.cfg"
```

---

### Task 2: Kiểm tra proxy dùng `deque` và ngưỡng cấu hình

**Files:**
- Modify: `login/control/backend.py` (`_proxy_run`, hằng `PROXY_WORKERS`)
- Test: `tests/test_workers.py`

**Interfaces:**
- Consumes: `Backend.worker(name)` từ Task 1.
- Produces: `_proxy_run` lấy worker từ `self.worker("proxy")`; hàng đợi nội bộ là `collections.deque`.

- [ ] **Step 1: Viết test thất bại**

```python
# tests/test_workers.py
async def test_proxy_run_honours_the_configured_worker_count(self):
    ctl = await make_controller(profile={"workers.proxy": "40"})
    await seed_proxies(ctl, 120)          # 120 dòng proxy giả
    Probe.delay = 0.02                    # Fake._proxy_check ngủ 0.02 s
    await ctl.backend.proxy_check({"all": True})
    await wait_job(ctl)
    self.assertLessEqual(Probe.peak, 40)
    self.assertGreaterEqual(Probe.peak, 35)   # thực sự dùng gần hết 40
    self.assertEqual(ctl.backend.proxy_job["done"], 120)

async def test_proxy_run_loses_no_row(self):
    ctl = await make_controller()
    await seed_proxies(ctl, 300)
    await ctl.backend.proxy_check({"all": True})
    await wait_job(ctl)
    seen = Probe.seen                       # mỗi id một lần gọi
    self.assertEqual(len(seen), 300)
    self.assertEqual(len(set(seen)), 300)
```

- [ ] **Step 2: Chạy test cho chắc là nó hỏng**

Expected: FAIL — `Probe.peak` chạm 8 vì `PROXY_WORKERS = 8` vẫn còn cứng.

- [ ] **Step 3: Cài đặt**

Đổi `queue = list(rows)` thành `queue = collections.deque(rows)`, `queue.pop(0)` thành `queue.popleft()` (thêm `import collections` nếu chưa có). Đổi `range(PROXY_WORKERS)` thành `range(self.worker("proxy"))`. Giữ nguyên toàn bộ logic đếm `done/alive/dead`. Trong `tests/launch.py`, `make_controller(profile=None)` dựng thư mục tạm, ghi `app.cfg` với hai trường API cộng các token trong `profile`, trả `(ctl)` đã `await ctl.open(True, Fake)`; `Probe` là lớp con `Fake` ghi lại `id` và số lần chạy song song đỉnh của `_proxy_check`.

- [ ] **Step 4: Chạy test**

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add tests/test_workers.py tests/launch.py login/control/backend.py
git commit -m "check proxies with a deque and a configured worker count"
```

---

### Task 3: Ghi health theo lô

**Files:**
- Modify: `login/control/backend.py` (`Registry.health_many`, `Backend.probe`, `Backend._bulk_run`)
- Test: `tests/test_workers.py`

**Interfaces:**
- Consumes: `Backend.worker("bulk")`, `Backend.worker("health")` từ Task 1.
- Produces:
  - `Registry.health_many(rows: list[tuple[int, str, str, int]]) -> None` — mỗi phần tử `(slot, health, note, until)`, một transaction
  - `Backend._record_health(n: int, health: str, note: str, until: int) -> None` — ghi ngay nếu buffer `None`, ngược lại nối vào buffer
  - `Backend.HEALTH_BATCH = 500`

- [ ] **Step 1: Viết test thất bại**

```python
def test_health_many_writes_every_row_in_one_transaction(self):
    # 500 dòng, đếm số lần commit bằng cách bọc db.commit
    self.assertEqual(commits, 1)
    self.assertEqual(len(reg.rows()), 500)

def test_bulk_health_flushes_per_batch_and_at_the_end(self):
    # 1200 tài khoản, HEALTH_BATCH=500 → 3 lần flush
    self.assertEqual(flushes, 3)
```

- [ ] **Step 2: Chạy test cho chắc là nó hỏng**

Expected: FAIL — `health_many` không tồn tại.

- [ ] **Step 3: Cài đặt**

`Registry.health_many` dùng `with self.db:` + `self.db.executemany("UPDATE accounts SET health=?, health_note=?, health_at=?, health_until=? WHERE slot=?", ...)`, tự tính `health_at=now` và `health_until=now+until if until else 0`. Trong `Backend`, thêm `self._health_buffer=None`. `probe` thay hai lệnh `self.registry.health(...)` bằng `self._record_health(...)`. `_bulk_run`: khi `op == "health"` đặt `self._health_buffer=[]`; `_record_health` nối vào buffer và khi `len(buffer) >= HEALTH_BATCH` gọi `flush` (đẩy qua `health_many`, xoá buffer). Trong `finally`, flush phần còn lại rồi trả `self._health_buffer=None`. `range(HEALTH_WORKERS if ... else BULK_WORKERS)` đổi thành `range(self.worker("health") if op=="health" else self.worker("bulk"))`.

- [ ] **Step 4: Chạy test**

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add tests/test_workers.py login/control/backend.py
git commit -m "batch health writes in one transaction per chunk"
```

---

### Task 4: Bộ nhớ đệm cho snapshot

**Files:**
- Modify: `login/control/backend.py` (`Backend.snapshot`, `Backend.__init__`)
- Test: `tests/test_workers.py`

**Interfaces:**
- Consumes: `Registry.labels()`, `Registry.proxy_rows()`, `Registry.proxy_bindings()`, `Registry.counts()`, `Registry.health_summary()` (đều đã có).
- Produces: `Backend._cached(name: str, build: Callable[[], Any]) -> Any` — dùng `self.db.total_changes` làm khoá; trả lại cùng object khi dữ liệu chưa đổi.

- [ ] **Step 1: Viết test thất bại**

```python
def test_snapshot_reuses_cached_lists_until_the_db_changes(self):
    a = ctl.backend.snapshot()
    b = ctl.backend.snapshot()
    self.assertIs(a["labels"], b["labels"])
    ctl.backend.registry.state(1, "reauth")
    c = ctl.backend.snapshot()
    self.assertIsNot(a["labels"], c["labels"])

def test_snapshot_still_returns_a_page_of_rows(self):
    self.assertEqual(len(ctl.backend.snapshot()["accounts"]), 1)
```

- [ ] **Step 2: Chạy test cho chắc là nó hỏng**

Expected: FAIL — `assertIs` sai vì mỗi lần dựng lại dict mới.

- [ ] **Step 3: Cài đặt**

Trong `__init__`: `self._memo={}`. `_cached` so `self._memo.get(name)` với `(self.db.total_changes, id)`; nếu khớp thì trả giá trị cũ, ngược lại gọi `build()`, lưu lại. Trong `snapshot`, bọc `labels`, `proxy_rows`, `proxy_bindings`, `counts`, `health_summary` qua `_cached`. Không đổi khoá/thứ tự của dict trả về.

- [ ] **Step 4: Chạy test**

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add tests/test_workers.py login/control/backend.py
git commit -m "memoise the snapshot collections until the database changes"
```

---

### Task 5: Pool nhập, `import_many` trả về ngay

**Files:**
- Modify: `login/control/backend.py` (`Backend.__init__`, `import_many`, `import_session`, thêm `_import_worker`, `_import_enqueue`, `import_stop`)
- Modify: `tests/test_local.py` (chỉ khi cần `Fake` trả `get_me` nhanh hơn; không đổi hành vi)
- Test: `tests/test_import_pool.py` (tạo mới)

**Interfaces:**
- Consumes: `Backend.worker("import")` từ Task 1; `IMPORT_LIMIT`, `IMPORT_BATCH`.
- Produces:
  - `Backend.import_queue: asyncio.Queue[int]`
  - `Backend.import_active: int` — số slot đang login
  - `Backend.import_task: asyncio.Task | None` — task gom các worker
  - `async def _import_worker(self) -> None`
  - `Backend.import_stop(self) -> None`
  - `self.imports` thêm khoá `"queued"`

- [ ] **Step 1: Viết test thất bại**

```python
# tests/test_import_pool.py
async def test_import_many_returns_before_login_finishes(...):
    # Fake có get_me ngủ 0.05 s; gửi một lô 3 tệp
    result = await backend.import_many({"files": files, "first": True, "total": 3})
    self.assertTrue(result["running"])
    self.assertEqual(backend.imports["queued"], 3)
    self.assertEqual(backend.imports["done"], 0)

async def test_pool_finishes_and_counts_match(...):
    await backend.import_many({"files": files, "first": True, "total": 3, "more": False})
    await backend.wait_imports(5)
    self.assertEqual(backend.imports["ok"] + backend.imports["failed"], 3)
    self.assertFalse(backend.imports["running"])

async def test_busy_slot_is_refused_while_queued(...):
    await backend.import_many({"files": files, "first": True, "total": 1})
    with self.assertRaises(Problem):
        backend.start("check", slot)

async def test_partial_last_chunk_does_not_overshoot_total(...):
    # total=5 nhưng thật ra 3 tệp, lô cuối nhỏ hơn IMPORT_BATCH
    self.assertLessEqual(backend.imports["done"], backend.imports["total"])
```

- [ ] **Step 2: Chạy test cho chắc là nó hỏng**

Expected: FAIL — `import_many` vẫn chờ login xong mới trả.

- [ ] **Step 3: Cài đặt**

`import_many` giữ nguyên phần kiểm tra và phần "rẻ" (giải mã, `session_ok`, `session_key_id`, cấp slot, `write_session`, ghép proxy), bỏ khối `await asyncio.wait_for(asyncio.shield(task), 120)` và logic `if n in self.clients`; thay bằng `self.import_queue.put_nowait(n)`, tăng `self.imports["queued"]`, trả `{"items": results, "running": True, "queued": ..., "done": ..., "ok": ..., "failed": ...}`. Thêm `Backend.wait_imports(timeout)` chỉ để test/`shutdown` chờ, không lộ ra HTTP. `_import_worker` lặp `await self.import_queue.get()`, tăng `import_active`, gọi `await self._import_login(n)` (Task 6), giảm biến đếm, tính `ok/failed`, và khi `queue.empty() and import_active == 0` đặt `running=False`, gọi `import_done()`. `import_stop` xoá `running`, xả hàng đợi, huỷ worker. Slot đang chờ phải có mặt trong `self.tasks` (hoặc một tập `self.import_slots`) để `start()` từ chối bằng "Phiên đang xử lý, vui lòng chờ."

- [ ] **Step 4: Chạy test**

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add tests/test_import_pool.py tests/test_local.py login/control/backend.py
git commit -m "run session imports through a parallel worker pool"
```

---

### Task 6: Phân loại lỗi và thử lại

**Files:**
- Modify: `login/control/backend.py` (thêm `_import_login`, `_import_retryable`)
- Test: `tests/test_import_pool.py`

**Interfaces:**
- Consumes: `Backend.import_queue`, `_import_worker` từ Task 5.
- Produces:
  - `Backend._import_login(n: int) -> tuple[bool, str]` — `(thành công, lý do lỗi)`
  - `Backend._import_retryable(exc: BaseException) -> str` — `"retry"`, `"flood"`, hoặc `"stop"`

- [ ] **Step 1: Viết test thất bại**

```python
async def test_transient_error_is_retried_once(...):
    Fake.fail_first = OSError("mạng rớt")
    await backend._import_login(1)
    self.assertEqual(Fake.opened_count_for_path(1), 2)

async def test_revoked_session_is_not_retried(...):
    Fake.error = errors.AuthKeyUnregisteredError(request=None)
    ok, reason = await backend._import_login(1)
    self.assertFalse(ok)
    self.assertEqual(Fake.opened_count_for_path(1), 1)

async def test_short_flood_wait_is_retried(...):
    Fake.error = errors.FloodWaitError(request=None, capture=3)
    ...
    self.assertEqual(Fake.opened_count_for_path(1), 2)

async def test_retry_does_not_double_count(...):
    self.assertEqual(backend.imports["done"], 1)

async def test_cancel_leaves_no_orphan_tasks(...):
    backend.import_stop()
    await asyncio.sleep(0)
    self.assertFalse([t for t in asyncio.all_tasks() if "import" in t.get_name()])
```

- [ ] **Step 2: Chạy test cho chắc là nó hỏng**

Expected: FAIL — chưa có `_import_login`.

- [ ] **Step 3: Cài đặt**

`_import_login` mở client từ `self.factory` (dùng chung `proxy_for_run(n)` như `run()`), gọi `is_user_authorized` + `get_me`, ghi `registry.state(n, "live")` khi thành công, luôn `disconnect` trong `finally`. `_import_retryable` trả `"flood"` cho `FloodWaitError` với `seconds <= 60`, `"stop"` cho `FloodWaitError > 60` và nhóm `AuthKeyUnregisteredError / SessionRevokedError / SessionExpiredError / UnauthorizedError / UserDeactivatedError / UserBannedInChannelError`, `"retry"` cho `OSError / asyncio.TimeoutError / ConnectionError`. Vòng thử lại tối đa 2 lần với nghỉ 5 s (tạm thời) hoặc đúng `seconds` (FloodWait ngắn). Chỉ kết quả cuối cùng cộng vào `done/ok/failed`. Lý do lỗi ghi vào `_import_record` bằng tiếng Việt như các thông báo hiện có.

- [ ] **Step 4: Chạy test**

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add tests/test_import_pool.py login/control/backend.py
git commit -m "retry transient import failures and stop on permanent ones"
```

---

### Task 7: Panel nhận 15.000 tệp

**Files:**
- Modify: `login/control/DEXTER-SESSION.html` (hằng `importMax`, câu mô tả trong trang Nhập)
- Test: `tests/check_layout.py` hoặc `tests/web_actions.mjs`

**Interfaces:**
- Consumes: `IMPORT_LIMIT = 15000` trong backend.
- Produces: `importMax = 15000`; câu mô tả đọc "tối đa 15000 tệp mỗi lượt".

- [ ] **Step 1: Viết test thất bại**

```python
def test_panel_accepts_fifteen_thousand_files():
    html = (root / "login" / "control" / "DEXTER-SESSION.html").read_text("utf-8")
    assert "importMax=15000" in html
    assert "tối đa 1000 tệp" not in html
```

- [ ] **Step 2: Chạy test cho chắc là nó hỏng**

Expected: FAIL — vẫn còn `importMax=1000`.

- [ ] **Step 3: Cài đặt**

Sửa đúng hai chỗ đã xác định (dòng 373 và 767). Đổi `IMPORT_LIMIT` trong `backend.py` thành `15000`. Không sửa gì khác trong tệp HTML.

- [ ] **Step 4: Chạy test**

Expected: PASS; sau đó chạy `tests/check_layout.py` và `tests/check_web.py` vẫn xanh.

- [ ] **Step 5: Commit**

```bash
git add login/control/DEXTER-SESSION.html login/control/backend.py tests/check_layout.py
git commit -m "raise the import limit to fifteen thousand files"
```

---

### Task 8: Bộ đo `check_bulk.py`

**Files:**
- Create: `tests/check_bulk.py`
- Create: `tests/bulk_harness.py` (proxy/echo giả trên loopback + sinh tệp session giả)

**Interfaces:**
- Consumes: toàn bộ Task 1–7.
- Produces: `python tests/check_bulk.py` in ra bảng số đo và trả mã thoát 0 khi mọi ngưỡng đạt.
- `bulk_harness.make_sessions(folder: Path, count: int) -> None`, `bulk_harness.echo_server() -> (host, port, stop)`

- [ ] **Step 1: Viết kịch bản đo (chưa cần pass)**

Đo bốn con số, in bảng: thời gian nhập 15.000 tệp đến khi pool xong (mục tiêu ≤ 6 phút, dùng `Fake` có delay 1 ms thay cho Telegram), RAM đỉnh bằng `psutil.Process().memory_info().rss` (≤ 700 MB), thời gian kiểm tra 15.000 proxy qua echo giả trên loopback (≤ 90 s), p95 của `snapshot()` trên 15.000 dòng (≤ 15 ms) đo 200 lần.

> `psutil==6.1.1` đã là phụ thuộc runtime (`login/requirements.txt`, dùng bởi
> `launcher.py` và `monitor/agent.py`), nên **không** thêm gì vào `requirements-build.txt`.
> Venv test chỉ cần `pip install psutil==6.1.1` một lần.

- [ ] **Step 2: Chạy và ghi lại số hiện tại**

Run: `python tests/check_bulk.py`
Expected: in bảng; có dòng nào vượt ngưỡng thì mã thoát 1 — đó là số để so.

- [ ] **Step 3: Sửa cho đạt ngưỡng**

Chỉ sửa nguyên nhân thật: nếu nhập chậm, xem `import_workers`; nếu snapshot chậm, xem chỗ còn truy vấn ngoài `_cached`; nếu RAM cao, xem chỗ giữ client. Ngưỡng ±25% trong `check_bulk.py` để không flaky trên CI chậm.

- [ ] **Step 4: Chạy lại**

Expected: PASS, mọi dòng ≤ ngưỡng.

- [ ] **Step 5: Commit**

```bash
git add tests/check_bulk.py tests/bulk_harness.py
git commit -m "measure bulk import, proxy check and snapshot latency"
```

---

### Task 9: Ghi số đo vào tài liệu và chạy toàn bộ kiểm tra

**Files:**
- Modify: `docs/superpowers/specs/2026-12-22-bulk-throughput-design.md` (mục "Cách đo")
- Modify: `.github/workflows/windows-exe.yml` (thêm bước chạy `tests/check_bulk.py`)

**Interfaces:**
- Consumes: kết quả Task 8.
- Produces: bảng số đo thật trong spec; CI chạy `check_bulk.py`.

- [ ] **Step 1: Thêm bước CI**

Thêm job step chạy `python tests/check_bulk.py` sau bước unittest, với `timeout-minutes: 15`.

- [ ] **Step 2: Ghi số đo**

Chép nguyên bảng in ra từ `check_bulk.py` vào mục "Cách đo" của spec, kèm ngày chạy và cấu hình máy (`cpu_count`, RAM).

- [ ] **Step 3: Chạy toàn bộ kiểm tra**

Run lần lượt: unittest discover (Global Constraints), `python tests/check_web.py`, `python tests/check_layout.py`, `python tests/check_browser.py`, `npm test` trong `cloudflare/`.
Expected: unittest 71+ xanh, 3 script kia thoát 0, toàn bộ node test xanh.

- [ ] **Step 4: Commit và push**

```bash
git add docs/superpowers/specs/2026-12-22-bulk-throughput-design.md .github/workflows/windows-exe.yml
git commit -m "record bulk throughput measurements and gate CI on them"
git push origin main
```

- [ ] **Step 5: Xác nhận workflow**

Kiểm tra qua GitHub REST API (dùng `User-Agent`, `gh` không có trên máy) rằng workflow cho commit vừa push kết thúc `success`, gồm cả job Build DEXTER Windows EXE.

---

### Task 10: Tăng tốc check spam lần hai — cryptg, lô 50, bỏ preflight proxy

**Files:**
- Modify: `login/requirements.txt` (thêm `cryptg`), `scripts/build_windows.py` (`--collect-all cryptg`)
- Modify: `login/control/backend.py` (`wave_sizes`, `_bulk_wave`, `_bulk_run`, `probe`, `_probe_once`,
  `_ask_spambot`, `proxy_for_check`, `WORKER_DEFAULTS`, `WORKER_LIMITS`, hằng số SpamBot, `spambot_lock`)
- Modify: `tests/test_workers.py`, `tests/test_health_batch.py`, `tests/test_local.py`,
  `tests/test_import_close.py`, `tests/test_import_retry.py`, `tests/check_bulk.py`
- Modify: `docs/superpowers/specs/2026-12-22-bulk-throughput-design.md` (mục 9)

**Nguyên nhân đo được:** profile 20 slot ở width 50 cho thấy `telethon/crypto/aes.py:237(decrypt)`
chạy 783.915 lần (40,3 s tottime / 54,7 s cumtime) vì thiếu `cryptg`; cộng thêm `proxy_for_run`
kiểm tra proxy trước (~1,1 s/tài khoản) và `conversation` cần client nhận update.

- [ ] **Step 1: AES bằng C**

Thêm `cryptg==0.6.1; sys_platform == "win32"` vào `login/requirements.txt` ngay sau Telethon, và
`--collect-all","cryptg` vào danh sách `--collect-all` trong `scripts/build_windows.py`. Thiếu bước
thứ hai thì EXE đóng băng vẫn âm thầm rơi về pyaes.

Run: `python -c "import cryptg, telethon.crypto.aes as a; print(a.aes)"`
Expected: in ra module AES của cryptg, không phải pyaes.

- [ ] **Step 2: Hình dạng lô**

Thêm `wave_sizes(total, width)` (hàm thuần, trả `[]` khi `total` bằng 0): lô đầu đầy `width`,
phần còn lại chia đều. `_bulk_run` nhánh `health` gọi `_bulk_wave` cho từng lô; `_bulk_wave`
`gather` cả lô, `save()` một lần cuối lô, dùng `self.clients[n]` nếu đang connected.

Run: `python -c "import sys; sys.path.insert(0,'login/control'); import backend; print(backend.wave_sizes(130,50))"`
Expected: `[50, 40, 40]`.

- [ ] **Step 3: Bỏ preflight proxy và đổi cách hỏi @SpamBot**

`proxy_for_check(n)` dùng thẳng proxy đã gán qua `proxy_pick`/`proxy_tuple`; `_probe_once` bắt
`OSError` khi connect để trả verdict `proxy`. `_ask_spambot` gửi `/start` rồi poll
`get_messages(min_id=...)` mỗi `SPAMBOT_POLL` tới `SPAMBOT_WAIT`, giữ nhánh `FloodWaitError`.
`_probe_once` thêm `receive_updates=False`, `connection_retries=1`. `PROBE_TIMEOUT` 60 → 25.
`spambot_lock` khởi tạo **sau** `self.workers` bằng `Semaphore(self.worker("spambot"))`.

- [ ] **Step 4: Mặc định worker**

`WORKER_DEFAULTS["health"] = 50`, `"spambot" = 50`; `WORKER_LIMITS["spambot"] = 200`. Giá trị vượt
trần vẫn rơi về mặc định như cũ (đây là test `test_garbage_worker_values_fall_back`).

- [ ] **Step 5: Test**

Thêm vào `test_health_batch.py`: `test_waves_are_split_with_a_full_first_wave`,
`test_each_wave_is_written_before_the_next_starts`, `test_a_running_client_is_reused_for_the_probe`.
Fake trong `test_local.py`, `test_import_close.py`, `test_import_retry.py`, `check_bulk.py` đổi
`conversation` → `send_message`/`get_messages`/`get_entity`.

Run: `python -m unittest discover -s tests -t tests`
Expected: xanh toàn bộ (107 test).

- [ ] **Step 6: Ngưỡng trong check_bulk.py**

Thêm `BUDGET_HEALTH = 0.30` (giây/tài khoản), `HEALTH_SAMPLE = 200`, hàm `measure_health(count, folder, spambot)`
và hai dòng "Check 1 tài khoản (không SpamBot)" / "(có SpamBot)" trong bảng.

Run: `python tests/check_bulk.py --quick`
Expected: mọi dòng đạt, hai dòng check ≤ 0,30 s.

- [ ] **Step 7: Đo đầy đủ và ghi số**

Run: `python tests/check_bulk.py`
Expected: mọi dòng đạt; chép bảng vào mục 9 của spec kèm ngày và cấu hình máy.

- [ ] **Step 8: Commit, push, cài EXE**

```bash
git add login/requirements.txt scripts/build_windows.py login/control/backend.py tests docs
git commit -m "check spam in fifty-wide waves with AES in C and no proxy preflight"
git push origin main
```

Sau khi `Build DEXTER Windows EXE` xanh: tải `DEXTER.exe` từ `desktop-latest`, so SHA-256, thay bản
trong `Downloads\DEXTER-WEB-CONTROL-FULL`, khởi động lại, kiểm `/health` và panel.
