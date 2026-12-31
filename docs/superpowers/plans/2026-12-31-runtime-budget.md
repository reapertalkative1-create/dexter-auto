# DEXTER runtime budget Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Giảm công việc lặp và tài nguyên giữ lại trên mỗi phiên, xác minh khi chạy dài.

**Architecture:** Giữ backend asyncio, kết nối riêng và dữ liệu SQLite hiện tại. Tách cập nhật sự kiện khỏi thao tác chỉ cần phản hồi; bảng điều khiển chọn mức chi tiết cần đọc cho mỗi lần làm mới.

**Tech Stack:** Python 3.12, Telethon 1.42.0, SQLite, JavaScript, Chrome, WebView2.

**Spec:** `docs/superpowers/specs/2026-12-31-runtime-budget-design.md`

## Global Constraints

- Hồ sơ tạm, không gửi thật. Giữ quy tắc hàng chờ và thời gian chờ 150–180 giây hoặc đủ FloodWait.
- Không sửa giao diện, thay định dạng cơ sở dữ liệu hoặc phá hợp đồng của API đầy đủ.
- Chạy lệnh Python từ gốc kho, dùng Python 3.12 của `.venv`.

## Review Focus

1. Đồng bộ sau 900 giây và bản sao cập nhật do chính yêu cầu tạo ra.
2. Huỷ trong lúc sao chép tệp và bấm Dừng/Bắt đầu ngay.
3. Chuyển vòng, xoá và tạo lại cụm có mã trùng.
4. Chọn nhanh tài khoản, sửa cụm khi phản hồi cũ đang về.
5. Ẩn và hiện cửa sổ trong khi tác vụ nền hoạt động.

### Task 1: Kết nối và thời gian chờ

**Files:** `login/control/backend.py`, `tests/test_runtime_budget.py`.

**Interfaces:** `_forward_wait(state, seconds)` và `_forward_session_view(session)` giữ `next_in` là số nguyên. `Backend.factory` tiếp tục nhận tuỳ chọn TelegramClient.

- [ ] Thêm kiểm thử `assertFalse(client.opts["receive_updates"])` cho chuyển tiếp, phiên cũ đóng khi đổi chế độ đăng nhập, QR vẫn nhận sự kiện, hàng đợi cạn khi hết hạn đồng bộ; một lần ngủ cho 180 giây, số giây giảm đúng.
- [ ] Chạy `python -m unittest discover -s tests -p test_runtime_budget.py` và xem lỗi của từng trường hợp.
- [ ] Tách vòng cập nhật không cần thiết khỏi phản hồi trực tiếp, dùng thời hạn đơn điệu và huỷ tác vụ để dừng.
- [ ] Chạy `python -m unittest discover -s tests` và kiểm tra kết quả OK.
- [ ] Commit `Reduce idle Telegram work and calculate countdowns on demand`.

### Task 2: Vòng đời phiên và bộ nhớ hàng chờ

**Files:** `login/control/backend.py`, `tests/test_runtime_budget.py`.

**Interfaces:** `forward_tasks[sid]` là tác vụ hiện tại; `close()` đợi cả tác vụ đang thu hồi. Giữ nguyên `forward_stop(cid=None, sid=None)` cho người gọi cũ.

- [ ] Kiểm thử `assertFalse(client.connected)`, `assertFalse(copy.exists())` sau thoát và khi huỷ giữa sao chép, `assertIs(forward_tasks[sid], new)` khi chạy lại; kiểm tra dừng trước khi tác vụ bắt đầu.
- [ ] Chạy `python -m unittest discover -s tests -p test_runtime_budget.py` và xác nhận lỗi.
- [ ] Theo dõi chủ sở hữu tác vụ, thu hồi các tác vụ đang đóng trước khi đóng cơ sở dữ liệu, giữ khoá nhóm cần xử lý trong mỗi vòng.
- [ ] Chạy `python -m unittest discover -s tests`, kết quả OK.
- [ ] Commit `Drain forward tasks and release per-session resources safely`.

### Task 3: Phản hồi trạng thái gọn

**Files:** `login/control/backend.py`, `login/control/server.py`, `tests/test_snapshot_forward.py`, `tests/test_local.py`.

**Interfaces:** `GET /accounts?compact=1` hỗ trợ `view=forward`, `session=<id>` và `picker=1`. `POST /forward` cho phép `compact: true`. Khi không yêu cầu trả gọn giữ nguyên dữ liệu cũ.

- [ ] Kiểm thử số hàng chi tiết trả về theo màn hình là `0, 0, 131`, kiểm tra số tổng qua cập nhật, chuyển vòng và tái sử dụng mã; kiểm tra tương thích.
- [ ] Chạy `python -m unittest discover -s tests -p test_snapshot_forward.py` và ca HTTP liên quan; xác nhận phản hồi cũ thừa nhóm.
- [ ] Chỉ đọc chi tiết được yêu cầu, tính số tổng theo vòng và bỏ dữ liệu không cần thiết trong phản hồi thao tác.
- [ ] Chạy `python -m unittest discover -s tests`, kết quả OK.
- [ ] Commit `Limit status reads to the requested queue and summary counts`.

### Task 4: Tải theo màn hình

**Files:** `login/control/DEXTER-SESSION.html`, `login/control/DEXTER-CONTROL.html`, `tests/web_actions.mjs`, `tests/check_layout.py`, `tests/desktop.mjs`.

**Interfaces:** Dùng các tham số nhiệm vụ 3 từ `listQuery()` và `forwardSend(body)`. `refresh()` vẫn phục vụ thao tác trực tiếp.

- [ ] Kiểm thử yêu cầu khi xem, đổi tài khoản, lọc, sửa, giữ cuộn, ẩn và hiện lại. Đảm bảo lần tải cũ không ghi đè lựa chọn và nội dung mới.
- [ ] Chạy `python tests/check_web.py`, `python tests/check_layout.py`, `python tests/check_desktop.py`, xem lỗi ở các yêu cầu thừa.
- [ ] Chỉ yêu cầu chi tiết cần dùng, bảo vệ phản hồi trễ, tạm ngừng làm mới định kỳ khi ẩn và làm mới khi hiện.
- [ ] Chạy lại các lệnh trên và `python tests/check_browser.py`, kết quả OK.
- [ ] Commit `Load only visible forward details and pause hidden dashboard polling`.

### Task 5: Duy trì phiên đang chạy khi Windows nhàn rỗi

**Files:** `login/control/server.py`, `tests/test_forward_power.py`, `README.md`.

**Interfaces:** Dùng `Controller.maintain()` và `backend.forward_runs` của nhiệm vụ 2. Gọi `SetThreadExecutionState(ES_SYSTEM_REQUIRED)` cho mỗi nhịp đang chạy có nguồn AC. Không dùng cờ hiển thị hoặc liên tục.

- [ ] Kiểm thử hai phiên đang chờ → dừng từng phiên → chạy lại → rút điện hoặc không rõ nguồn → cắm lại → thoát. Quan sát lệnh Windows và nhịp 5 giây, kiểm tra cả hệ điều hành khác và lỗi đọc nguồn.
- [ ] Chạy `python -m unittest discover -s tests -p test_forward_power.py -v`; mong đợi thiếu báo hoạt động khi phiên đang chạy.
- [ ] Thêm kiểm tra nguồn và báo hoạt động khi có phiên đang chạy ngay trong vòng bảo trì. Ghi rõ giới hạn trên pin và khi ngủ thủ công trong hướng dẫn.
- [ ] Chạy lại kiểm thử mục tiêu, kiểm tra API Windows thật, `python -m unittest discover -s tests` và các kiểm thử giao diện. Chỉ chấp nhận khi không có lỗi và gói nguồn Windows giữ nguyên.
- [ ] Commit `Report active forwarding to Windows while connected to AC power`.

## Kiểm chứng và phát hành

- [ ] Đối chiếu cùng tải 142 × 131 trước và sau trong ít nhất 35 phút, đánh giá CPU, RAM riêng, dữ liệu, số tác vụ và kết nối; thêm thử nghiệm nhiều vòng, nhiều lần dừng.
- [ ] Kiểm tra 6 bộ cục bộ, kiểm tra thay đổi toàn nhánh. Chỉ gộp khi không còn lỗi quan trọng.
- [ ] Đồng bộ `main`, xác nhận ba CI thành công, kiểm tra SHA-256, sao lưu, cập nhật các bản đang dùng khi an toàn và xác nhận `/health` 200.
