# DEXTER AUTO — Web Monitor

Phần web giám sát độc lập cho DEXTER trên Cloudflare Workers. Backend nghiệp vụ DEXTER hiện tại tiếp tục chạy local tại 127.0.0.1:8765 trên Windows hoặc Ubuntu. Không mở cổng nghiệp vụ hay xuất Session, OTP, API ID/Hash ra Internet.

Trạng thái triển khai: chưa cấu hình Cloudflare trên tài khoản thật. Xem `docs/DEPLOY.md` sau khi các file triển khai được thêm.

Module này là phần bổ sung giám sát chỉ đọc, không phải bản chuyển toàn bộ dashboard DEXTER sang web online. Source nghiệp vụ cũ không bị ghi đè.