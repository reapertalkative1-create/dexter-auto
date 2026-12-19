# DEXTER — Kết nối bằng mã từ web
1. Mở https://dexter-auto.finnhr.workers.dev/ và chọn Windows hoặc VPS, nhấn Tạo mã kết nối.
2. Mở DEXTER.exe (Windows) hoặc bash START-CONNECT.sh (Ubuntu, cần Python 3.10+). Dán mã và nhấn Kết nối. Không cần nhập URL, secret HEX 64 ký tự hoặc chạy SETUP.
3. Giữ ứng dụng chạy. Web tự đọc trạng thái, CPU/RAM và độ trễ TCP. Mỗi mã dùng một lần, hết hạn 10 phút; phiên tự gia hạn khi hoạt động. Nếu đóng ứng dụng, tạo mã mới khi mở lại. Ngắt trên web thu hồi quyền agent ngay. Ngắt trên ứng dụng chỉ dừng gửi dữ liệu.
4. Backend DEXTER gốc vẫn chạy riêng ở cổng 8765. Đây là giám sát chỉ đọc, không chứa hoặc mở từ xa chức năng Telegram hay SSH.

Cloudflare Workers: deploy từ main, npx wrangler@4 deploy. Migration v2-invites tạo binding INVITE_DEVICES. Không cần BACKEND_ENROLL_TOKEN cho luồng mới. API cũ vẫn tương thích, không công khai secret. Mỗi phiên mới được cách ly bằng mã ngẫu nhiên, token browser/agent riêng; có giới hạn tạo mã và thời hạn lưu. Không cần Tunnel. Nếu Cloudflare trả 403, kiểm tra Access/WAF, không vượt qua chính sách.

Windows: GitHub Actions Build DEXTER Windows EXE tạo DEXTER.exe duy nhất (không ký Authenticode), cùng hướng dẫn và SHA256 trong ZIP. Kiểm thử chạy dữ liệu giả, không chứng minh kết nối Cloudflare thật.

## Trạng thái kết nối
Windows và VPS có thể ghép nối đồng thời, độc lập. Kết nối online nghĩa là Cloudflare nhận heartbeat trong 90 giây; không phụ thuộc việc cổng 8765 đang mở. Nếu cổng đó chưa mở, web và EXE hiển thị riêng là chưa phát hiện dịch vụ nghiệp vụ. Điều này không kích hoạt backend nghiệp vụ, cũng không xác nhận chức năng Telegram hoạt động. Giữ thiết bị bật, có Internet và agent đang chạy; phiên tự gia hạn khi hoạt động như trước. Khi mất heartbeat hoặc hết phiên, trạng thái phản ánh đúng tình trạng, không giả lập online.

## Gia hạn kết nối
Không còn giới hạn cố định 24 giờ cho luồng mã từ web. Phiên có thời hạn không hoạt động 30 ngày, tự gia hạn bằng heartbeat xác thực (ghi gia hạn mỗi 7 ngày). Mã chưa dùng vẫn hết hạn 10 phút. Agent giữ token trong RAM và thử lại sau 30 giây khi mất mạng; khi đóng tiến trình vẫn cần ghép nối lại. Phiên cũ còn hiệu lực được gia hạn khi heartbeat tiếp theo đến; phiên đã hết hạn không được khôi phục. Xóa trên web thu hồi ngay. Không thay đổi phạm vi giám sát chỉ đọc.
