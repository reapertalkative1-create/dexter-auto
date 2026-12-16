# DEXTER AUTO — Web Monitor

Module giám sát độc lập cho DEXTER trên Cloudflare Workers. Backend DEXTER gốc tiếp tục chạy local tại 127.0.0.1:8765. Dashboard công khai không cần đăng nhập. Monitor chỉ kiểm tra cổng TCP, không xử lý dữ liệu Telegram. Giao diện web dùng bố cục Claude-style của bản local, với trạng thái Windows/VPS, điều hướng và cài đặt theme; nghiệp vụ vẫn local. Hướng dẫn: [DEPLOY.md](docs/DEPLOY.md).

Không phải bản chuyển toàn bộ dashboard DEXTER sang web online. Trạng thái deploy Cloudflare cần kiểm tra trong tài khoản Cloudflare.
