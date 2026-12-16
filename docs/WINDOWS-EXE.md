# DEXTER — Kết nối bằng mã từ web
1. Mở https://dexter-auto.finnhr.workers.dev/ và chọn Windows hoặc VPS, nhấn Tạo mã kết nối.
2. Mở DEXTER.exe (Windows) hoặc bash START-CONNECT.sh (Ubuntu, cần Python 3.10+). Dán mã và nhấn Kết nối. Không cần nhập URL, secret HEX 64 ký tự hoặc chạy SETUP.
3. Giữ ứng dụng chạy. Web tự đọc trạng thái, CPU/RAM và độ trễ TCP. Mỗi mã dùng một lần, hết hạn 10 phút; phiên tối đa 24 giờ. Nếu đóng ứng dụng, tạo mã mới khi mở lại. Ngắt trên web thu hồi quyền agent ngay. Ngắt trên ứng dụng chỉ dừng gửi dữ liệu.
4. Backend DEXTER gốc vẫn chạy riêng ở cổng 8765. Đây là giám sát chỉ đọc, không chứa hoặc mở từ xa chức năng Telegram, proxy hay SSH.

Cloudflare Workers: deploy từ main, npx wrangler@4 deploy. Migration v2-invites tạo binding INVITE_DEVICES. Không cần BACKEND_ENROLL_TOKEN cho luồng mới. API cũ vẫn tương thích, không công khai secret. Mỗi phiên mới được cách ly bằng mã ngẫu nhiên, token browser/agent riêng; có giới hạn tạo mã và thời hạn lưu. Không cần Tunnel. Nếu Cloudflare trả 403, kiểm tra Access/WAF, không vượt qua chính sách.

Windows: GitHub Actions Build DEXTER Windows EXE tạo DEXTER.exe duy nhất (không ký Authenticode), cùng hướng dẫn và SHA256 trong ZIP. Kiểm thử chạy dữ liệu giả, không chứng minh kết nối Cloudflare thật.

## Trạng thái kết nối
Windows và VPS có thể ghép nối đồng thời, độc lập. Kết nối online nghĩa là Cloudflare nhận heartbeat trong 90 giây; không phụ thuộc việc cổng 8765 đang mở. Nếu cổng đó chưa mở, web và EXE hiển thị riêng là chưa phát hiện dịch vụ nghiệp vụ. Điều này không kích hoạt backend nghiệp vụ, cũng không xác nhận chức năng Telegram hoạt động. Giữ thiết bị bật, có Internet và agent đang chạy; phiên tối đa 24 giờ như trước. Khi mất heartbeat hoặc hết phiên, trạng thái phản ánh đúng tình trạng, không giả lập online.
