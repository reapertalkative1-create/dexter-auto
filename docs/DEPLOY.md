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
3. URL mặc định: https://dexter-auto.finnhr.workers.dev/. Giao diện Windows chỉ có Sao chép mã và Tạo mã mới. Nếu máy chưa có token thiết bị, cấu hình một lần bằng SETUP-CONNECT.bat: nhập secret Cloudflare (64 hex) vào trình thiết lập riêng. Nó được mã hóa bằng Windows DPAPI theo tài khoản hiện tại, không ghi vào source. Nếu đã đặt DEXTER_ENROLL_TOKEN trong môi trường hoặc có token thiết bị còn hiệu lực, bỏ qua bước này. Sau đó START-CONNECT.bat tự tạo mã và tự thử lại khi mất mạng. Không gửi secret hoặc mã lên GitHub. VPS vẫn dùng terminal, URL mặc định và biến DEXTER_ENROLL_TOKEN hoặc nhập một lần lúc chạy. Mã ghép nối được tạo trên máy, chỉ gửi hash khi tạo mã.
4. Trên web Tổng quan chọn đúng Windows/VPS, dán mã, nhấn Kết nối backend. Mã dùng một lần, hết hạn 10 phút. Phiên browser lưu trong tab, hết hạn sau 24h. Khi hết phiên hoặc mất tab, Windows nhấn Tạo mã mới. Tạo mã mới thay mã chờ trước đó; khi mã mới được dùng, phiên web cũ bị thu hồi. VPS khởi động lại agent để nhận mã mới.
5. Giữ agent đang chạy; heartbeat 30 giây, offline sau 90 giây không nhận. Mất mạng agent tự thử lại. Ngắt ghép nối thu hồi phiên trên server.

Có hai slot cố định Windows/VPS, mỗi slot một agent và một phiên trình duyệt. Mã enrollment dùng chung cho hai slot, chỉ người vận hành biết. Trạng thái được lưu tối thiểu trong Durable Object, không chứa tài khoản, OTP, proxy hoặc Session. Không dùng lại mã enrollment cho dịch vụ khác. Endpoint monitor cũ vẫn tương thích nếu đã cấu hình Tunnel, nhưng UI mới dùng API ghép nối.

## Kiểm thử
node --test cloudflare/*.test.mjs
python -m unittest discover -s monitor -v

Triển khai Cloudflare và kiểm thử Windows/VPS thật cần thực hiện trong tài khoản và máy của người dùng. Không tuyên bố các API Telegram đã chuyển lên web.

## Xử lý lỗi 403
403 ở bước đăng ký không phải mã hết hạn: Worker hiện trả 401 cho secret sai, còn 403 có thể đến từ Cloudflare Access/WAF hoặc cấu hình triển khai. Kiểm tra đúng URL, bản deploy mới, Events/Access trong Cloudflare. Không tắt bảo vệ chung hoặc cố vượt qua chính sách. Nếu thiếu secret, cấu hình BACKEND_ENROLL_TOKEN trên Worker và chạy SETUP-CONNECT.bat một lần. Không lưu khóa vào GitHub.

## Kiểm thử lặp
GitHub Actions chạy 100 chu kỳ tạo mã / ghép nối / thu hồi qua storage giả lập và 100 chu kỳ controller trên mỗi OS. Kiểm thử GUI chạy trên Ubuntu Xvfb bằng backend giả. Không kết nối tài khoản Telegram, không gửi 100 yêu cầu vào Worker đang sử dụng.

## Bản EXE Windows
Xem [WINDOWS-EXE.md](WINDOWS-EXE.md). Workflow Build DEXTER Windows EXE đóng gói và kiểm tra file thực thi, không chứa secret.
