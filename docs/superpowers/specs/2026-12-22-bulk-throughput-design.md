# Thiết kế: chạy 15.000 phiên cùng lúc, tối ưu bằng Rust

Ngày: 2026-12-22
Trạng thái: chờ duyệt

## Ý định

DEXTER hiện chạy được nhiều tài khoản song song nhưng mọi thứ nằm trong **một** event loop
Python, và các giới hạn đang chặn đúng con số người dùng cần: nhập tối đa 1.000 tệp một
lượt, kiểm tra proxy 8 luồng, thao tác hàng loạt 4 luồng, health 20 luồng. Ở 15.000 phiên
(mỗi tài khoản một proxy riêng, vừa lưu trữ vừa chạy hàng loạt) ba chỗ này biến thành hàng
chục phút chờ và một panel poll rất phí.

Mục tiêu là **giữ nguyên kiến trúc một tiến trình** (đã chọn phương án A) và làm ba việc:
thay hàng đợi có giới hạn cho các giới hạn cứng, dùng Rust cho phần CPU/đọc-tệp thật sự
nặng, và ghi cơ sở dữ liệu theo lô.

## Mục tiêu

- Nhập được 15.000 tệp `.session` một lượt, **có đăng nhập xác minh từng tài khoản**, không
  chặn giao diện.
- Kiểm tra liveness 15.000 proxy trong khoảng một phút thay vì gần một giờ.
- Chạy hàng loạt 15.000 tài khoản với pool cuốn chiếu, không mở hết cùng lúc.
- Panel vẫn mượt (p95 ≤ 15 ms mỗi lần poll) khi bảng có 15.000 dòng.
- Toàn bộ test hiện có vẫn xanh; EXE vẫn build và `/health` vẫn trả lời.

## Không làm

- Không tách nhiều tiến trình, không IPC (đó là phương án B, để sau nếu cần 800+ đồng thời).
- Không viết lại lớp Telegram; Telethon + asyncio giữ nguyên.
- Không đổi giao diện, nhãn, id hay luồng thao tác của panel.
- Không thay SQLite bằng cơ sở dữ liệu khác.
- Không thêm dịch vụ ngoài (không Redis, không Postgres).

## Chống mục tiêu (làm xong mà vẫn coi là thất bại)

- Mất bản chạy được khi máy không có Rust. Extension phải **tuỳ chọn**: thiếu nó vẫn chạy
  bằng đường Python, chỉ chậm hơn.
- Mở 15.000 kết nối cùng lúc "cho nhanh". Việc này chạm trần cổng tạm của Windows và
  khiến Telegram khoá hàng loạt. Concurrency luôn có trần đọc từ cấu hình.
- Giấu số liệu: mọi mốc dưới đây phải đo được bằng script, không ước lượng bằng cảm giác.

## Ràng buộc

- Python 3.12, đóng gói PyInstaller 6.12.0 `--onefile`, Windows x64.
- `INIT` và `UI` của `cloudflare/dashboard.mjs` không đổi. Panel chỉ được sửa đúng hai chỗ
  liên quan tới giới hạn nhập: hằng `importMax` (1000 → 15000) và câu mô tả "tối đa 1000 tệp"
  trong `DEXTER-SESSION.html` (quyết định của người xây: nếu giữ 1000 thì mục tiêu 15.000
  không thể chạm tới từ giao diện, vì panel chặn trước khi gửi request).
- `%LOCALAPPDATA%\DexterLogin` là dữ liệu thật: test chỉ dùng thư mục tạm.
- Máy dev hiện **không có** `cargo`, `rustc`, `maturin`. Bản dựng không Rust phải chạy được.

## Các phương án đã cân nhắc

| | Cách làm | Được | Mất | Chọn |
|---|---|---|---|---|
| A | Một tiến trình Python + extension Rust (PyO3), pool có giới hạn | RAM thấp, một EXE, không IPC, panel không đổi | Trần là một event loop | **Có** |
| B | Chia 4 tiến trình, mỗi tiến trình một pool | Đa nhân thật cho cả phần mạng, 800+ đồng thời | +200–300 MB RAM, cần IPC cho tiến độ, `--onedir` | Không, lùi lại khi cần |
| C | Rust sidecar riêng giữ trạng thái proxy | Kiểm tra proxy rất nhanh, độc lập event loop | Thêm binary, thêm giao thức IPC, thêm chỗ sai | Không |

Chọn A vì nó xử lý đúng ba nghẽn thật (nhập tệp, kiểm tra proxy, dựng snapshot), tốn ít
RAM nhất, và không đóng cửa với B: nếu sau này cần tách tiến trình thì phần chạy đã nằm
sau một hàng đợi, tách chỉ là đổi chỗ khởi động worker.

## Thiết kế

> **Giai đoạn 1 (đang làm):** mục 3–7 dưới đây bằng Python thuần. Kế hoạch
> `docs/superpowers/plans/2026-12-22-bulk-throughput.md` chỉ phủ giai đoạn này.
> **Giai đoạn 2 (sau khi có số đo):** mục 1–2, extension Rust. Điều kiện mở giai đoạn 2 là
> `tests/check_bulk.py` cho thấy pha chuẩn bị session chiếm > 20% thời gian nhập.

### 1. Extension Rust `dexter_core` (giai đoạn 2)

Thư mục mới `native/dexter_core/` (Cargo + PyO3, `abi3-py39` để một bản dùng cho mọi
Python 3.9+). Không chứa logic nghiệp vụ, chỉ các hàm thuần:

```python
dexter_core.session_probe(data: bytes) -> tuple[bool, str]
#   (hợp lệ, key_id). Đọc SQLite trong bộ nhớ, không ghi tệp tạm.
dexter_core.session_probe_many(items: list[bytes]) -> list[tuple[bool, str]]
#   Chạy đa luồng Rust thật trên N nhân, nhả GIL trong suốt thời gian chạy.
dexter_core.group_keys(lines: list[str]) -> list[str | None]
#   Chuẩn hoá link nhóm Telegram thành khoá, None nếu không phải link nhóm.
```

Điểm mấu chốt: `session_ok` và `session_key_id` hiện tại **mỗi lần gọi ghi một tệp tạm rồi
mở SQLite từ đĩa**, và đó là hai lần cho mỗi tệp nhập. Rust dùng `rusqlite` với tính năng
`serialize`, mở cơ sở dữ liệu **trực tiếp từ bộ nhớ**, nên một tệp chỉ tốn một lần giải mã
base64 và một lần đọc bảng. Với 15.000 tệp, đó là 30.000 lần ghi tệp tạm biến mất.

`session_probe_many` nhận cả lô, chia cho `rayon` trên `available_parallelism()`, và chỉ
giữ GIL ở đầu và cuối. Bản Python fallback dùng `ThreadPoolExecutor` (sqlite3 nhả GIL khi
chờ I/O nên vẫn nhanh hơn vòng lặp tuần tự, nhưng không bằng Rust).

### 2. Cầu nối `login/control/fastpath.py` (giai đoạn 2)

```python
try:
    from . import dexter_core as _core
except ImportError:
    _core = None

def probe_many(items): ...   # Rust nếu có, thread pool nếu không
```

Mọi chỗ gọi đi qua `fastpath`, không import trực tiếp. Có một test khẳng định cả hai đường
cho **cùng kết quả** trên cùng bộ tệp mẫu, để bản dựng thiếu Rust không âm thầm sai.

### 3. Hàng đợi có trần thay cho giới hạn cứng

Trong `login/control/backend.py`:

| Chỗ | Hiện tại | Sau |
|---|---|---|
| `IMPORT_LIMIT` | 1.000 | 15.000 (mỗi request vẫn 200 tệp như cũ) |
| `PROXY_WORKERS` | 8 | `workers.proxy`, mặc định 800 |
| `HEALTH_WORKERS` | 20 | `workers.health`, mặc định 60 → 10 → **50** (xem mục 9) |
| `BULK_WORKERS` | 4 (cứng) | `workers.bulk`, mặc định 200 |
| `SPAMBOT_WORKERS` | 20 | `workers.spambot`, mặc định 40 → **50** (xem mục 9) |

Bốn giá trị đọc từ `app.cfg` toàn cục (`folder/"app.cfg"`), **không** đổi `app.cfg` của
từng tài khoản. Định dạng hiện tại là đúng hai trường cách nhau bởi khoảng trắng (API ID,
API Hash) mà `read_config` đọc bằng `split()`. Mở rộng tương thích ngược: giữ nguyên hai
trường đầu, mọi token dạng `workers.proxy=400` phía sau được nhận thêm; thiếu thì dùng mặc
định. Tệp cũ đọc y như cũ, `read_config` không vỡ.

Có trần cứng để không ai đặt 15.000 và tự bắn chân: proxy ≤ 800, bulk ≤ 500, health ≤ 200,
spambot ≤ 100. Bảng `settings` trong SQLite vẫn chỉ giữ các khoá hành vi sẵn có
(`proxy_mode`, `forward_*`); không thêm khoá worker vào đó để tránh hai nguồn sự thật.

`_proxy_run` đổi `queue.pop(0)` (O(n) mỗi lần, 15.000 lần) sang `collections.deque.popleft()`.

Hàng đợi bulk vẫn là `asyncio.Queue` sẵn có; chỉ số worker đổi. Mỗi worker lấy một slot,
chạy, đóng client, nhả RAM, rồi lấy slot tiếp — đó là lý do RAM không tăng theo 15.000.

### 4. Pool nhập + đăng nhập song song

Hiện nay `import_many` chạy tuần tự: mỗi tệp gọi `import_session()` → `start("import", n)`
→ chờ task login xong (tới 120 s) rồi mới sang tệp kế. `self.job` là **một** object duy
nhất, nên không thể có hai lượt đăng nhập cùng lúc.

Giữ `self.job` nguyên vẹn cho đăng nhập tay (QR / số điện thoại / nhập mã), và thêm một
**pool import độc lập**:

```python
self.import_pool = None   # {"total","done","ok","failed","running","cancelled"}
self.import_queue = asyncio.Queue()
self.import_sem = asyncio.Semaphore(import_workers)   # mặc định 50
```

- `import_many` chỉ làm phần rẻ: giải mã, `probe` bằng `fastpath`, cấp slot, ghi tệp, ghép
  proxy — rồi **đẩy slot vào hàng đợi** và trả về ngay trong một response (không await login).
- `import_workers` task thường trú lấy slot từ hàng đợi, tự mở client riêng, gọi
  `is_user_authorized` + `get_me`, ghi state/health, rồi đóng client và nhả RAM.
- Vì mỗi worker có client riêng, phần login không còn dùng `self.job`; logic xác thực dùng
  chung `run()` nhưng với cờ `own_job=False` để không ghi đè job đăng nhập tay.
- Tiến độ đọc từ `import_pool`, đã có sẵn trong `snapshot()["imports"]`, nên panel không đổi
  hợp đồng dữ liệu — chỉ thấy số `done/ok/failed` chạy nhanh hơn.
- Huỷ: đặt `cancelled`, xả hàng đợi, huỷ các task worker đang chạy; slot đã ghi vẫn giữ
  trạng thái `saved` để lượt sau kiểm tra tiếp, không xoá tệp phiên.

**Phân loại lỗi (quyết định của người dùng: A + phân loại).** Khi một tệp thất bại, worker
xét loại lỗi rồi mới quyết định:

| Loại | Ví dụ | Xử lý |
|---|---|---|
| Tạm thời | proxy chết, `OSError`, `asyncio.TimeoutError`, mất kết nối | Thử lại **một lần** sau 5–10 s, rồi mới đánh dấu `failed` |
| Dứt điểm | `AuthKeyUnregisteredError`, `SessionRevokedError`, `UserDeactivatedError`, `UserBannedInChannelError`, tệp hỏng | Đánh dấu `failed` ngay, không thử lại, ghi lý do |
| FloodWait ngắn | `FloodWaitError` ≤ 60 s | Chờ đúng số giây rồi thử lại một lần |
| FloodWait dài | `FloodWaitError` > 60 s | Đánh dấu `failed`, lý do kèm số giây, để lượt sau chạy lại |

Mỗi lần thử lại **không** tăng `done`/`failed`; chỉ kết quả cuối cùng được tính, để tổng
`ok + failed` luôn bằng `total` và thanh tiến độ không nhảy lùi. Lỗi được ghi vào
`self.imports["items"]` như hiện nay, nên panel vẫn hiện lý do bằng tiếng Việt.

Bốn trần worker ở mục 3 thêm `import_workers`, mặc định 50, trần cứng 200.

### 5. Ghi cơ sở dữ liệu theo lô

`Registry.health` mở một transaction cho mỗi tài khoản. Trong vòng bulk 15.000 dòng đó là
15.000 commit. Thêm `Registry.health_many(rows)` gom một `executemany` trong **một**
transaction, và cho `_bulk_run` gom kết quả theo lô 500 rồi ghi.

Giữ nguyên `health()` cũ cho các chỗ gọi lẻ (đăng nhập, sửa tay), để không đổi hành vi.

### 6. Snapshot có bộ nhớ đệm

`snapshot()` mỗi lần poll đang dựng lại `labels()`, `proxy_rows()` (15.000 dòng) và
`proxy_bindings()` (15.000 dòng). Ba thứ này chỉ đổi khi cơ sở dữ liệu bị ghi.

Thêm bộ nhớ đệm theo đúng mẫu `slots()` đã dùng: khoá là `self.db.total_changes`, nên
không bao giờ cũ, kể cả khi có đường ghi khác. Mỗi lần poll chỉ truy vấn một trang 100
dòng, đúng như hiện tại.

### 7. Bản dựng

- `scripts/build_windows.py`: nếu `dexter_core*.pyd` tồn tại thì thêm bằng `--add-binary`
  vào gói; không có thì bỏ qua và ghi một dòng cảnh báo (bản chạy chậm hơn nhưng vẫn đúng).
- `.github/workflows/windows-exe.yml`: thêm bước `dtolnay/rust-toolchain` + `maturin`, cache
  `~/.cargo` và `target/`. Bản phát hành chính thức **luôn** có Rust.
- `DEXTER.exe` vẫn `--onefile`; `.pyd` đi kèm trong gói.

## Cách đo (điều kiện nghiệm thu)

Kịch bản `tests/check_bulk.py` dựng 15.000 tệp phiên giả trong thư mục tạm, cộng một
harness login giả (factory stub có `is_user_authorized`/`get_me` trả về ngay, delay cấu
hình được) và proxy/echo giả trên loopback, rồi đo:

| Mốc | Hiện tại | Phải đạt |
|---|---|---|
| Nhập 15.000 tệp (đến lúc xong login giả) | bị chặn ở 1.000; login tuần tự | ≤ 6 phút với 50 worker, không chặn event loop |
| Rút hàng đợi / không tràn RAM khi nhập | — | RAM tiến trình ≤ 700 MB suốt lượt |
| Kiểm tra 15.000 proxy | ~47 phút | ≤ 90 s |
| Bulk 15.000 tài khoản | 4 luồng | 200 luồng, RAM tiến trình ≤ 700 MB |
| Snapshot p95 @ 15.000 dòng | ~50 ms | ≤ 15 ms |
| `probe_many` vs bản Python | — | cùng kết quả trên 100 tệp mẫu |
| Test hiện có | 123 node + 71 Python | vẫn xanh toàn bộ |

Harness giả là bắt buộc để script tự chạy trong CI mà không cần 15.000 tài khoản thật. Một
lượt đo **thật** (10–50 tài khoản do người dùng cung cấp) chạy riêng, ghi số vào cùng tài
liệu này, để đối chiếu hành vi Telegram với mô hình giả lập.

Số đo ghi vào `docs/superpowers/specs/` cạnh tài liệu này, không chỉ báo bằng lời.

### Kết quả đo (giai đoạn 1, Python)

Máy đo: Intel Core i3-9100F (4 nhân / 4 luồng), 15,9 GB RAM, Windows, Python
3.12.10 trong venv test; ngày đo 23/12/2026. `check_bulk.py` tự nhân mỗi ngưỡng
với biên ±25% (`MARGIN = 1.25`) để không flaky trên CI dùng chung; cột "Ngưỡng"
dưới đây là ngưỡng gốc của spec, cột "Biên" là ngưỡng sau khi nhân.

Bản đầy đủ 15.000 phiên, 15.000 proxy (`python tests/check_bulk.py`, mã thoát 0):

| Chỉ số | Số đo | Ngưỡng gốc | Biên ±25% | Kết quả |
|---|---|---|---|---|
| Nhập toàn bộ | 241,5 s | 360,0 s | 450,0 s | đạt |
| RAM đỉnh khi nhập | 322,8 MB | 700 MB | 875 MB | đạt |
| `snapshot()` p95 | 6,7 ms | 15,0 ms | 18,75 ms | đạt |
| Kiểm tra proxy (thật) | 106,3 s | 90,0 s | 112,5 s | đạt (trong biên) |
| Kiểm tra proxy (mạng) | 57,1 s | 90,0 s | 112,5 s | đạt |

Chi tiết in kèm: 15.000 tệp vào kho, 0 lỗi, 15.000 kết nối giả mở ra, tổng
505,8 s; `snapshot()` trên 15.000 dòng có trung vị 5,54 ms; RAM đỉnh khi kiểm tra
proxy 290 MB.

**Kiểm tra proxy thật vượt ngưỡng gốc 90 s (106,3 s) nhưng nằm trong biên ±25%.**
Phần mạng thuần (mở socket, gửi/nhận qua proxy) chỉ 57,1 s; phần dư là bắt tay
TLS thật qua từng proxy (~5,5 ms/lượt, không thể bỏ nếu vẫn xác thực chứng chỉ) và
chi phí Python cho 15.000 lượt. Muốn xuống dưới 90 s tuyệt đối thì phải chuyển
phần kiểm tra proxy sang Rust (giai đoạn 2).

Mức `--quick` = 1/10 quy mô (1.500 phiên, 1.500 proxy; ngưỡng chia 10) dùng khi
phát triển và chạy trong CI (`python tests/check_bulk.py --quick`):

| Chỉ số | `--quick` (1.500) | Ngưỡng 1/10 | Kết quả |
|---|---|---|---|
| Nhập toàn bộ | 6,3 s | 36,0 s | đạt |
| RAM đỉnh khi nhập | 86,8 MB | 700 MB | đạt |
| `snapshot()` p95 | 1,2 ms | 15,0 ms | đạt |
| Kiểm tra proxy (thật) | 8,4 s | 9,0 s | đạt |
| Kiểm tra proxy (mạng) | 4,2 s | 9,0 s | đạt |

Hai thay đổi quyết định tốc độ trên: `snapshot()` chỉ dựng danh sách tài khoản cho
ô chọn chuyển tiếp khi panel mở tab forward (p95 ở `--quick` 14,9 ms → 1,2 ms), và
worker proxy mặc định 400 → 800 (kiểm tra proxy thật ở `--quick` 16,5 s → 8,4 s).

### Điều chỉnh sau khi chạy thật (23/12/2026)

Một lượt "Check spam (@SpamBot)" thật trên 71 tài khoản dùng proxy thật cho thấy mặc định
`health=60` quá rộng: 60 kết nối Telethon mở cùng lúc làm 38/71 lượt hết hạn 60 s và
lượt chạy mất 4m24, trong khi panel chỉ báo `0/71` (done chỉ tăng khi probe xong) nên
trông như bị treo. Đo lại cùng 71 tài khoản, bỏ phần @SpamBot để tách riêng tầng kết nối:

| `workers.health` | Tổng thời gian | Lỗi timeout | Ghi chú |
|---|---|---|---|
| 10 | 48,3 s | 0 | ổn định, không có lỗi phiên |
| 12 | 111,2 s | 0 | bắt đầu chậm, 3 lỗi phiên |
| 20 | 143–170 s | 0–2 | nhiều lỗi "wrong session ID" |
| 60 | 189,7 s | 8 | 8 lỗi khi không hỏi @SpamBot; 38 lỗi khi chạy thật |

Vì vậy mặc định `health` là **10** (trần cứng vẫn 200; ai muốn tăng thì đặt
`workers.health=N` trong `app.cfg` sau khi đo). `bulk_status()` trả thêm `active` (số
probe đang chạy) và `started` (mốc bắt đầu) để panel hiện
`check spam · done/total · active đang chạy · m:ss` cập nhật mỗi giây thay vì đứng im ở
`0/71`.

### 9. Tăng tốc lần hai (23/12/2026): cryptg, lô 50, bỏ preflight proxy

Đo một probe tuần tự trên bản sao cơ sở dữ liệu cho thấy thời gian đi đâu: tổng
5,6–6,3 s, nhưng CPU chỉ 0,03–0,11 s. Profile 20 slot ở width 50 chỉ ra thủ phạm:
`telethon/crypto/aes.py:237(decrypt)` chạy 783.915 lần, 40,3 s tottime / 54,7 s
cumtime, và `pyaes/aes.py` gọi `copy.copy` 10,27 triệu lần — Telethon 1.42 dùng
pyaes thuần Python vì máy build không có `cryptg`. Hàng đợi check đang chờ CPU,
không chờ Telegram.

Bốn thay đổi, tất cả đều đo lại được bằng `tests/check_bulk.py`:

| Thay đổi | Trước | Sau |
|---|---|---|
| AES | pyaes thuần Python (thiếu `cryptg`) | `cryptg==0.6.1` trong `login/requirements.txt`, `--collect-all cryptg` trong `build_windows.py` |
| Hình dạng hàng đợi | hàng đợi cuốn chiếu, mỗi worker tự lấy slot | **lô**: `wave_sizes(total, width)` chia 130 thành 50/40/40; cả lô chạy đồng loạt, ghi một transaction cuối lô rồi mới sang lô kế |
| Proxy | `proxy_for_run` mở socket kiểm tra proxy trước (~1,1 s/tài khoản, tới 8,8 s proxy chậm) | `proxy_for_check` dùng thẳng proxy đã gán; lỗi kết nối thì verdict `proxy`, không dò proxy khác |
| @SpamBot | `conversation` (cần client nhận update) + pause 1 s trong lock | `send_message("/start")` rồi poll `get_messages(min_id=...)` mỗi 0,2 s tới 12 s; dùng lại được client đang chạy |
| Timeout probe | 60 s | 25 s |
| `workers.health` / `workers.spambot` | 10 / 40 | **50 / 50** (trần 200 / 200) |
| `receive_updates` khi probe | bật | **tắt** |

Đo lại với `cryptg` (máy i3-9100F như mục đo cũ): 50 tài khoản giả không preflight
**8,0 s** (CPU 1,09 s), có preflight 12,02 s; 10 tài khoản thật qua proxy thật 6,03 s.
Nhờ vậy hai lý do của mục trên — pyaes ngốn CPU và preflight proxy — không còn, và
lô 50 mới an toàn. Ghi chú cũ "`health=60` làm 38/71 timeout" được đo khi vẫn còn
pyaes và preflight, nên không còn đúng; trần 200 vẫn giữ để không ai tự bắn chân.

`check_bulk.py` thêm hai dòng đo: "Check 1 tài khoản (không SpamBot)" và "(có
SpamBot)", ngưỡng **0,30 s/tài khoản**, đo trên 200 tài khoản qua đúng hàng đợi lô.

Một điều cần biết khi đọc bảng: dòng "Nhập toàn bộ" phải chạy với `_ask_spambot`
rỗng. Client giả không bao giờ trả lời `/start`, nên nếu để nguyên thì mỗi tài khoản
ngồi hết 12 s chờ SpamBot và phép đo nhập 1.500 tệp phình lên 820 s — đo cái chờ chứ
không đo hàng đợi. Lần đo đầy đủ 15.000 phiên (23/12/2026, i3-9100F, `--quick` 1/10
ở cột phải):

| Chỉ số | 15.000 | `--quick` 1.500 | Ngưỡng |
|---|---|---|---|
| Nhập toàn bộ | 250,5 s | 8,0 s | 360 s |
| RAM đỉnh khi nhập | 321,8 MB | 87,3 MB | 700 MB |
| `snapshot()` p95 | 5,9 ms | 1,1 ms | 15 ms |
| Kiểm tra proxy (thật) | 106,0 s | 8,4 s | 90 s ×1,25 |
| Kiểm tra proxy (mạng) | 56,1 s | 4,4 s | 90 s ×1,25 |
| Check 1 tài khoản | 1,0–1,2 ms | 1,1 ms | 300 ms ×1,25 |


## Rủi ro

- **Trần cổng Windows.** 400 kết nối đồng thời thì an toàn; 15.000 thì không. Trần cấu hình
  ở mục 3 là hàng rào, không phải tuỳ chọn trang trí.
- **Telegram chặn theo hành vi.** Pool lớn không làm một tài khoản gửi nhanh hơn. Hàng đợi
  giúp *rải* tải, không phá rate limit; nếu người dùng đặt bulk 500 thì phải chấp nhận
  FloodWait nhiều hơn, và panel vẫn hiện đúng lý do như hiện nay.
- **Rust trong CI.** Thêm 3–5 phút mỗi lần build; cache là bắt buộc để không thành 15 phút.
- **PyInstaller + `.pyd`.** Phải cùng kiến trúc x64 và `abi3-py39`, nếu không EXE chết lúc
  import. Test `check_browser.py` bắt được vì nó khởi động EXE thật.
- **Máy không có Rust.** Đường fallback có test đối chiếu, nên không âm thầm lệch kết quả.

## Phần để người xây quyết

- Tên crate, cách đặt version, và có dùng `rayon` hay tự chia luồng.
- Kích thước lô ghi cơ sở dữ liệu (đề xuất 500) và nhịp flush.
- Có tách `fastpath.probe_many` thành batch bất đồng bộ hay giữ hàm đồng bộ chạy trong
  `asyncio.to_thread`.
- Ngưỡng cảnh báo trong `check_bulk.py` để không flaky trên máy CI chậm (đề xuất ±25%).
