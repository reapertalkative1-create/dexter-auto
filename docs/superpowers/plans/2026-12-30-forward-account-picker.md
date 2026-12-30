# Danh sách chọn tài khoản chuyển tiếp — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Cùng một biểu mẫu tạo cụm từ Quản lý Session và FORWARD, với danh sách chọn tài khoản riêng.

**Architecture:** Bảng điều khiển giữ hai tập số tài khoản riêng cho biểu mẫu và hộp chọn. Đối chiếu chúng với dữ liệu chuyển tiếp mới nhất; yêu cầu dữ liệu này khi đang ở FORWARD hoặc khi biểu mẫu mở.

**Tech Stack:** HTML, CSS, JavaScript, Python, Playwright.

**Spec:** `docs/superpowers/specs/2026-12-30-forward-account-picker-design.md`

## Global Constraints

Tiếng Việt, một tài khoản một cụm. Giữ API, quy tắc gửi và đếm ngược. Chỉ kiểm thử trên hồ sơ tạm, cổng trống. Giữ nguyên Worker.

## Review Focus

- Tài khoản đã thuộc cụm hoặc thiếu điều kiện không được chọn.
- Lọc, đổi trang, Hủy và Esc giữ lựa chọn đúng phạm vi.
- Dữ liệu thay đổi trong lúc chọn không đưa tài khoản đã có cụm vào yêu cầu tạo.
- Sửa cụm nhiều phiên giữ đủ thành viên, kể cả phiên không còn khả dụng.
- Tên dài, màn hình hẹp và danh sách trống vẫn thao tác được.

---

### Task 1: Biểu mẫu và hộp chọn

**Files:** `login/control/DEXTER-SESSION.html`, `tests/web_actions.mjs`, `tests/check_layout.py`.

**Interfaces:** `forwardPicked(): number[]`, `openForwardForm(cluster, slots?)`, `drawForward()` dùng `data.forward.saved` và `clusters[].sessions`; `#forwardPicker` hiển thị 50 dòng mỗi trang.

- [ ] `web_actions.mjs`: thay kiểm tra select nhiều dòng bằng `assert.deepEqual([...ctx.forwardPicked()],[1])` sau chọn nhóm và Xong. Kiểm tra Hủy, hết tài khoản, chọn hết qua trang, tìm theo tên và loại tài khoản vừa có cụm.
- [ ] `check_layout.py`: thử tìm kiếm, Esc, tên dài, hai cỡ màn hình, thành viên chỉ đọc; `assert.ok(el.scrollWidth<=el.clientWidth)` và chân hộp luôn thấy.
- [ ] Chạy `python tests/check_web.py` và `python tests/check_layout.py`, xác nhận thiếu hộp chọn.
- [ ] Thay select Ctrl bằng danh sách checkbox tìm kiếm được, ba mục, chọn nhanh theo nhóm và thanh hành động. Tóm tắt thành viên; giữ mã cụm sau khi lưu và hiển thị tiến độ đúng cụm. Sửa bài viết gửi một số tài khoản thuộc cụm theo API cũ.
- [ ] Chạy lại hai kiểm thử và xác nhận đạt.

### Task 2: Tạo cụm từ Quản lý Session và phát hành

**Files:** cùng các tệp trên.

**Interfaces:** `#bulkForward` gọi `openForwardForm(null, [...selection])`; `listQuery()` bổ sung `view=forward` khi mở biểu mẫu. Không thay điều hướng trang cha.

- [ ] Chrome: chọn tài khoản rảnh, đã có cụm và thiếu điều kiện; `assert.equal(await form.locator("#forwardStart").isDisabled(),true)` khi thiếu bài viết. Kiểm tra số bỏ qua, đóng giữ nguyên lựa chọn, không bắt đầu. Kiểm thử chọn theo bộ lọc trên 100 tài khoản.
- [ ] Chạy hai kiểm thử trên và xác nhận thiếu `#bulkForward`.
- [ ] Thêm nút, tải danh sách theo nhu cầu, báo số lượng và nguyên nhân bỏ qua. Giữ đủ lựa chọn theo bộ lọc qua các trang, báo số ngoài trang cho mọi thao tác hàng loạt.
- [ ] Xác nhận `python -m unittest discover -s tests`, `python tests/check_web.py`, `python tests/check_layout.py`, `python tests/check_browser.py`, `python tests/check_desktop.py`, `node --test cloudflare/` thành công.
- [ ] Commit theo đường dẫn qua `git commit -F .git/commit-msg.txt`, rà soát độc lập, tích hợp vào main và đẩy. CI 3/3 rồi kiểm tra SHA-256, sao lưu, cài EXE và xác nhận `/health` 200.
