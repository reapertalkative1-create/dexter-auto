# Kế hoạch sửa số thành viên và chọn tất cả

**Mục tiêu:** Giữ nhóm trống, chọn đủ kết quả trên mọi trang.
**Kiến trúc:** Dọn liên kết trong SQLite khi mở kho và khi xoá. Dùng `/select` hiện có cho ô chọn trong bảng HTML.
**Công nghệ:** Python, SQLite, JavaScript, Chrome.
**Thiết kế:** `docs/superpowers/specs/2026-12-30-group-selection-design.md`

## Ràng buộc
Chỉ kiểm thử trên hồ sơ tạm. Giữ đủ bộ lọc, xác nhận xoá và số đã chọn ngoài trang.

## Điểm cần rà soát
Xoá từng tài khoản và hàng loạt; mở kho cũ còn liên kết thừa; dùng lại vị trí; bỏ chọn từ trang hai; phản hồi chậm khi đổi bộ lọc.

### Task 1: Nhóm và danh sách tài khoản
- [ ] `tests/test_local.py`: kiểm tra nhóm `aaa` có 132 thành viên còn 0 sau xoá, không mất nhóm hay thành viên hợp lệ khi mở lại.
- [ ] `tests/web_actions.mjs`, `tests/check_layout.py`: kiểm tra ô chọn lấy đủ danh sách, chọn một phần, bỏ chọn, đổi bộ lọc khi đang tải.
- [ ] Chạy kiểm thử mới, xác nhận lỗi đếm và giới hạn 100.
- [ ] `login/control/backend.py`: dọn `group_members` khi khởi tạo `Registry` và trong giao dịch `remove`.
- [ ] `login/control/DEXTER-SESSION.html`: dùng một ô Chọn tất cả theo kết quả lọc, bỏ nút trùng và bỏ qua phản hồi cũ.
- [ ] Chạy `python -m unittest discover -s tests`, `python tests/check_web.py`, `python tests/check_layout.py`, `python tests/check_browser.py`, `python tests/check_desktop.py`, `node --test cloudflare/`. Yêu cầu mã thoát 0.
- [ ] Ghi thay đổi, kiểm tra, đẩy main, xác minh CI và SHA-256, sao lưu, cài EXE, kiểm tra `/health`.
