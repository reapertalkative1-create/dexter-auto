# Bố cục tài khoản B — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Tách 6 nút kết nối và 12 nút kiểm tra, bỏ các dòng lặp.

**Architecture:** Giữ dữ liệu và bộ lọc của bảng tài khoản. Mỗi nhóm tự xuống dòng; thanh thao tác quản lý lựa chọn.

**Tech Stack:** HTML, CSS, JavaScript, Playwright, Python.

**Spec:** `docs/superpowers/specs/2026-12-30-account-layout-design.md`

## Global Constraints

Tiếng Việt; giữ thứ tự, cách đếm và hành vi lọc. Chỉ thử trên hồ sơ tạm và cổng trống. Không sửa máy chủ, chuyển tiếp hoặc Worker.

## Review Focus

- Trạng thái 0 vẫn bấm được và rõ khi chọn.
- Bấm lại bỏ lọc và đồng bộ danh sách.
- Màn hình hẹp không tràn hoặc chồng hai nhóm.
- Bỏ chọn hết không làm mất bộ lọc.
- Tổng nhãn và số đã chọn chỉ xuất hiện đúng nơi.

---

### Task 1: Bảng thống kê và thao tác

**Files:** `tests/browser.mjs`, `tests/web_actions.mjs`, `login/control/DEXTER-SESSION.html`.

**Interfaces:** `drawTiles()` đọc `data.counts`, `data.health_counts` và `accountFilter.value`; `stateTile(key,count,tone,text,health,chosen)` trả nút lọc. Giữ `selectCount`, `tileSelected`, `labelFilter`.

- [ ] Chrome: giữ kiểm tra 6/12, chuyển kiểm tra nút bỏ chọn sang `#bulkBar`. Kiểm tra `assert.equal(await panel.locator(".dash small,#healthLine").count(),0)`, `aria-pressed` cho số 0 và bấm lại. Ở chiều rộng lớn và nhỏ, kiểm tra `assert.ok(connection.bottom<=health.top && !overflow)` bằng kích thước thực của nhóm.
- [ ] Trong `web_actions.mjs` chọn tài khoản rồi bấm bỏ chọn: `assert.equal($("selectCount").textContent,"0 đã chọn")`, giữ `accountFilter.value`, kiểm tra tổng nhãn trong lựa chọn đầu của `labelFilter`.
- [ ] Chạy `python tests/check_browser.py` và `python tests/check_web.py`, xác nhận thất bại do bố cục cũ.
- [ ] Sửa CSS và `drawTiles()` trong panel: hai nhóm có tiêu đề, nút tên + số, làm mờ số 0 chưa chọn. Bỏ `#healthLine` tổng hợp, giữ huy hiệu từng tài khoản và phân trang. Đặt nút bỏ chọn cạnh `selectCount`, tổng nhãn ở bộ lọc.
- [ ] Xác nhận `python -m unittest discover -s tests`, `python tests/check_web.py`, `python tests/check_layout.py`, `python tests/check_browser.py`, `python tests/check_desktop.py`, `node --test cloudflare/` đều thành công.
- [ ] Kiểm tra diff, commit theo đường dẫn với `git commit -F .git/commit-msg.txt`, đẩy main. Chờ CI 3/3, xác minh SHA-256 EXE, sao lưu, cập nhật, khởi động và kiểm tra `/health` 200.
