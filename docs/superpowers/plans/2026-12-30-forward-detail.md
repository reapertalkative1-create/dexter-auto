# Kế hoạch mở rộng Chi tiết cụm

> Thực hiện theo `executing-plans` hoặc `subagent-driven-development`, đánh dấu từng bước.

**Mục tiêu:** Đọc nhanh 142 tài khoản, lọc và xem danh sách nhóm của một tài khoản trong cùng cửa sổ.

**Kiến trúc:** Chỉ sửa hộp Chi tiết cụm trong bảng điều khiển. `drawForwardView()` lấy dữ liệu hiện có, lọc phiên, giữ lựa chọn và cập nhật hai danh sách độc lập.

**Công nghệ:** HTML, CSS, JavaScript, Node và Chrome.

**Thiết kế:** `docs/superpowers/specs/2026-12-30-forward-detail-design.md`

## Ràng buộc

Giao diện tiếng Việt. Không đổi cách gửi, dữ liệu đã lưu, API, đếm ngược hay lệnh Dừng. Chỉ thử trên hồ sơ tạm.

## Điểm cần rà soát

- Cửa sổ 390 × 720: không tràn ngang hoặc mất nút thao tác.
- Nhiều phiên: giữ vị trí hai thanh cuộn khi làm mới.
- Tài khoản đổi trạng thái trong lúc lọc: không hiển thị nhóm của tài khoản đã bị ẩn.
- Lý do dài: đọc được đầy đủ và không lặp đồng hồ.
- Dừng riêng: không gửi lệnh dừng cả cụm.

### Task 1: Chi tiết cụm hai bảng

- [ ] `tests/web_actions.mjs`: kiểm tra tìm `#290`, lọc chờ nguồn, kết quả rỗng, đổi trạng thái, nhóm và thông báo đúng với lựa chọn; phân biệt lệnh theo phiên và theo cụm.
- [ ] `tests/check_layout.py`: kiểm tra bố cục với dữ liệu mô phỏng 142 phiên và 131 nhóm. Ở chiều rộng 1500, kiểm tra `assert.ok(dialogWidth >= frameWidth * 0.9)` và hai bảng cạnh nhau. Kiểm tra cuộn, lý do dài, trường hợp hẹp 390 × 720.
- [ ] Chạy `python tests/check_web.py` và `python tests/check_layout.py` để xác nhận giao diện cũ thiếu bộ lọc và bị giới hạn ở 452 px.
- [ ] `login/control/DEXTER-SESSION.html`: đặt chiều rộng gần hết vùng làm việc, hai cột khi đủ chỗ, hai bảng xếp dọc khi hẹp. Giữ tiêu đề bảng và thanh thao tác cố định. Đưa nguồn ra khỏi chuỗi thống kê, chỉ giữ một nút đóng.
- [ ] Trong `drawForwardSessions(c)` và `drawForwardViewRows(c)`, hiển thị một dòng mỗi phiên, tìm theo số, lọc trạng thái, đánh dấu dòng đang chọn, hiện một thông báo và cho từng danh sách cuộn độc lập. Khi mở lại đặt lại bộ lọc; khi cập nhật giữ lựa chọn nếu còn khớp.
- [ ] Chạy `python -m unittest discover -s tests`, `python tests/check_web.py`, `python tests/check_layout.py`, `python tests/check_browser.py`, `python tests/check_desktop.py`, `node --test cloudflare/`. Tất cả phải trả mã 0.
- [ ] Ghi thay đổi theo đường dẫn, rà soát, gộp vào main, đẩy và chờ CI 3/3. Kiểm tra SHA-256, sao lưu, cài EXE và kiểm tra `/health` 200.
