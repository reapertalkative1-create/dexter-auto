# Kế hoạch thu gọn thanh trạng thái

> Dùng `executing-plans` hoặc `subagent-driven-development` để thực hiện theo danh sách bên dưới.

**Mục tiêu:** Hiện đúng các nút hữu ích theo phương án A.
**Kiến trúc:** `drawTiles()` đọc số liệu toàn kho và tạo một hàng tự xuống dòng. Giữ `accountFilter` làm nguồn trạng thái lọc.
**Công nghệ:** HTML, CSS, JavaScript, Node, Chrome.
**Thiết kế:** `docs/superpowers/specs/2026-12-30-compact-status-design.md`

## Ràng buộc
Giữ tiếng Việt, đủ bộ lọc và cách tính hiện có. Chỉ thử với hồ sơ tạm.

## Điểm cần rà soát
Kho rỗng còn Tất cả 0; bộ lọc rỗng vẫn bỏ được; trạng thái mới tự hiện; tổng không đổi theo trang; màn hẹp không tràn.

### Task 1: Thanh trạng thái
- [ ] `tests/web_actions.mjs`: kiểm tra `assert.deepEqual(filters, ["","h:ok","h:blocked"])` cho 27 đã lưu, 26 sạch, 1 tạm khoá. Đổi 1 tài khoản sang đang kết nối, kiểm tra cả hai trạng thái xuất hiện. Kiểm tra kho rỗng, tổng khi lọc và bỏ lọc.
- [ ] `tests/browser.mjs`: kiểm tra đủ 18 lựa chọn trong menu, nút có số 0 biến mất, hàng gọn ở 1920 và không tràn ở 480.
- [ ] Chạy `python tests/check_web.py`, xác nhận thất bại do còn nút thừa.
- [ ] Trong `login/control/DEXTER-SESSION.html`, sửa `drawTiles()` và CSS để bỏ ô rỗng, Đã lưu trùng tổng và nhãn hàng thừa. Giữ nút Tất cả.
- [ ] Chạy `python -m unittest discover -s tests`, lần lượt `python tests/check_web.py`, `python tests/check_layout.py`, `python tests/check_browser.py`, `python tests/check_desktop.py`, `node --test cloudflare/`; yêu cầu mã thoát 0.
- [ ] Ghi thay đổi theo đường dẫn, đẩy `main`, xác minh CI 3/3, SHA-256, sao lưu, cài EXE và kiểm tra `/health` 200.
