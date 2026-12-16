# DEXTER AUTO — Ghép nối backend qua HTTPS

## Phạm vi
Website công khai không có màn hình login; thông tin trạng thái thiết bị ghép nối cần mã. Agent chủ động gửi telemetry qua HTTPS, không cần Tunnel hay mở cổng. Chỉ đọc trạng thái TCP cổng 8765 và CPU/RAM toàn máy (psutil tùy chọn), không mở API Session, Forward, proxy, database, SSH hay điều khiển từ xa. Các mục chưa hỗ trợ hiển thị rõ ngay trên web, không chuyển về localhost. Backend DEXTER gốc vẫn cần chạy riêng.

## Cloudflare (một lần)
1. Worker dexter-auto đã liên kết main, deploy command npx wrangler@4 deploy. Migration v1-pair tạo SQLite Durable Objects, binding PAIR_DEVICES.
2. Tạo secret ngẫu nhiên 64 hex bằng `python -c "import secrets; print(secrets.token_hex(32))"` trên máy của bạn.
3. Cloudflare > Worker > Settings > Variables and Secrets > Add > Secret: BACKEND_ENROLL_TOKEN. Dán giá trị trên và lưu/deploy. Không đưa mã lên GitHub hoặc chat.
4. Dùng URL HTTPS Worker thật đang hoạt động.

## Windows / Ubuntu
1. Chạy DEXTER gốc như thường lệ (DEXTER.exe hoặc start-ubuntu.sh). Không mở cổng 8765 ra Internet.
2. Tải ZIP repo mới, giải nén. Windows nhấn START-CONNECT.bat; Ubuntu chạy bash START-CONNECT.sh. Python 3.10+ cần có. Nếu muốn CPU/RAM, cài psutil trong Python chạy agent (python -m pip install psutil).
3. URL mặc định: https://dexter-auto.finnhr.workers.dev/. Windows mở giao diện DEXTER CONNECT (Tkinter, cần Python có Tcl/Tk). Chỉ nhập BACKEND_ENROLL_TOKEN lần đầu. Agent lưu token thiết bị qua Windows DPAPI theo tài khoản Windows; không lưu mã enrollment. Lần sau tự tạo mã mới. Nút Sao chép mã và Mở web giúp ghép nối nhanh. VPS vẫn dùng terminal, URL mặc định và mã enrollment từ biến môi trường hoặc nhập lúc khởi động. Mã ghép nối 32 ký tự được tạo trên thiết bị, chỉ gửi SHA-256 lên Worker lúc tạo mã.
4. Trên web Tổng quan chọn đúng Windows/VPS, dán mã, nhấn Kết nối backend. Mã dùng một lần, hết hạn 10 phút. Phiên browser lưu trong tab, hết hạn sau 24h. Khi hết phiên hoặc mất tab, Windows nhấn Tạo mã mới. Tạo mã mới thay mã chờ trước đó; khi mã mới được dùng, phiên web cũ bị thu hồi. VPS khởi động lại agent để nhận mã mới.
5. Giữ agent đang chạy; heartbeat 30 giây, offline sau 90 giây không nhận. Mất mạng agent tự thử lại. Ngắt ghép nối thu hồi phiên trên server.

Có hai slot cố định Windows/VPS, mỗi slot một agent và một phiên trình duyệt. Mã enrollment dùng chung cho hai slot, chỉ người vận hành biết. Trạng thái được lưu tối thiểu trong Durable Object, không chứa tài khoản, OTP, proxy hoặc Session. Không dùng lại mã enrollment cho dịch vụ khác. Endpoint monitor cũ vẫn tương thích nếu đã cấu hình Tunnel, nhưng UI mới dùng API ghép nối.

## Kiểm thử
node --test cloudflare/*.test.mjs
python -m unittest discover -s monitor -v

Triển khai Cloudflare và kiểm thử Windows/VPS thật cần thực hiện trong tài khoản và máy của người dùng. Không tuyên bố các API Telegram đã chuyển lên web.
