# Cài đặt DEXTER

## Windows x64

Giải nén và chạy DEXTER.exe. Xem [hướng dẫn Windows](WINDOWS-EXE.md). Khi nâng cấp, đóng cả hai ứng dụng cũ. Không cần mở cổng mạng hoặc chuyển dữ liệu Telegram. Để tự đóng gói trên Windows x64, dùng Node.js 22 và Python 3.12, chạy các lệnh sau tại thư mục mã nguồn.

```sh
python -m pip install -r requirements-build.txt
python scripts/build_windows.py
dist/DEXTER.exe --self-test
```

## Ubuntu

Trên Ubuntu Desktop, cài Python 3.10 trở lên, python3-venv, xdg-utils và trình duyệt. Chạy `bash START-CONNECT.sh` từ thư mục mã nguồn. Mã ghép nối trên web dùng loại Ubuntu VPS. Máy không có màn hình dùng `bash START-CONNECT.sh --monitor` để gửi trạng thái. Đăng nhập Telegram cần phiên đồ họa để người dùng xác nhận trên máy.

## Ghép nối

Trên trang cục bộ, chọn Đồng bộ trạng thái lên web, lấy mã ghép nối từ Trung tâm vận hành và dán tại đây. Mã dùng một lần. DEXTER giữ kết nối ghép nối qua các lần mở. Chọn Ngắt kết nối để xóa khóa trên máy hoặc xóa thiết bị trên web để thu hồi quyền. API Telegram được nhập riêng trong Cài đặt trên máy chạy backend.

Trạng thái kết nối web dựa trên lần cập nhật gần nhất trong 90 giây. Ứng dụng máy tính kiểm tra dịch vụ nội bộ tại 127.0.0.1:18769. Trình giám sát VPS không màn hình giữ phép đo TCP cổng 8765 cho dịch vụ cũ. Trạng thái đăng nhập Telegram được kiểm tra riêng trong danh sách tài khoản.

## Cloudflare

Triển khai tại thư mục có wrangler.jsonc bằng `npx wrangler@4 deploy` trong tài khoản được cấp quyền. Giữ các binding PAIR_DEVICES và INVITE_DEVICES cùng lịch sử migration. Trang https://dexter-auto.finnhr.workers.dev được phép gửi yêu cầu mở xác nhận đăng nhập đến ứng dụng trên chính máy truy cập. Các tên miền khác có thể đăng nhập trực tiếp trong DEXTER. Không mở cổng nội bộ ra Internet.

Gói Windows mới nhất nằm trong mục Artifacts của quy trình Build DEXTER Windows EXE trên GitHub Actions. GitHub có thể yêu cầu đăng nhập.
