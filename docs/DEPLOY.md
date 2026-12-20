# Cài đặt DEXTER

## Windows x64

Giải nén và chạy `DEXTER.exe`. Khi nâng cấp, đóng ứng dụng cũ và giữ nguyên thư mục dữ liệu. Không cần mở cổng mạng hoặc chuyển dữ liệu Telegram.

Để chạy từ mã nguồn trên Windows x64 (Python 3.12, Node.js 22), dùng `START-CONNECT.bat` hoặc `MO-SESSION.cmd`; lần đầu script tạo venv và cài `login/requirements.txt`. Có thể chạy trực tiếp `pythonw login/control/launcher.py` sau khi cài thư viện.

Để tự đóng gói `DEXTER.exe`:

```sh
python -m pip install -r requirements-build.txt
python scripts/build_windows.py
dist/DEXTER.exe --self-test
```

## Ubuntu Desktop

Cài Python 3.10 trở lên, `python3-venv`, `xdg-utils` và trình duyệt. Chạy `bash START-CONNECT.sh` từ thư mục mã nguồn để tạo venv, cài thư viện và mở backend cùng dashboard. Cổng 18769 chỉ nhận yêu cầu nội bộ; không mở cổng ra Internet.

## Ubuntu VPS không màn hình

Chạy `bash START-CONNECT.sh --monitor` (hoặc `python3 monitor/invite_cli.py`). Tạo mã kết nối trong mục Trung tâm vận hành trên web rồi dán vào đây. Tiến trình gửi trạng thái kết nối, CPU/RAM và tự gia hạn khi hoạt động; mã hết hạn sau 30 ngày không hoạt động. Đây là kết nối giám sát chỉ đọc, không phải điều khiển từ xa. Đăng nhập Telegram cần phiên đồ họa để xác nhận trên máy.

## Cloudflare

Triển khai tại thư mục có `wrangler.jsonc` bằng `npx wrangler@4 deploy` trong tài khoản được cấp quyền. Giữ binding `INVITE_DEVICES` và lịch sử migration; migration `v3-remove-pair` xóa Durable Object pairing cũ. Trang https://dexter-auto.finnhr.workers.dev là tên miền được phép nhúng phần điều khiển. Không mở cổng nội bộ ra Internet.

Bản Windows mới nhất luôn có tại https://github.com/reapertalkative1-create/dexter-auto/releases/download/desktop-latest/DEXTER.exe (release `desktop-latest`, tự cập nhật sau mỗi lần build thành công trên nhánh main). Mục Artifacts của quy trình **Build DEXTER Windows EXE** trên GitHub Actions giữ bản của từng lần chạy; gói đầy đủ (mã nguồn và `DEXTER.exe`) nằm trong **DEXTER full administration package**.
