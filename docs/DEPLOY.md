# Deploy DEXTER AUTO Web Monitor

## Phạm vi
Đây là module giám sát chỉ đọc, không phải bản di chuyển toàn bộ frontend DEXTER. DEXTER gốc (DEXTER-PLAYWRIGHT-CI-FULL) vẫn chạy riêng ở 127.0.0.1:8765. Module không đọc database, Session, OTP, API ID/Hash và không gọi API nghiệp vụ. Trạng thái online chỉ xác nhận cổng TCP đang mở, không xác nhận tài khoản Telegram hoặc chức năng bên trong đang hoạt động.

## 1. Windows và Ubuntu VPS
- Chạy DEXTER gốc như trước.
- Tạo secret ngẫu nhiên chữ/số ít nhất 32 ký tự, mỗi máy dùng một secret riêng. Đặt biến môi trường DEXTER_HEALTH_TOKEN bằng secret đó trong tiến trình monitor. Không commit secret.
- Chạy `python monitor/health.py` (Windows) hoặc `python3 monitor/health.py` (Ubuntu).
- Monitor chỉ nghe 127.0.0.1:8766. Chỉ cấu hình Tunnel tới cổng 8766; tuyệt đối không cấu hình tới cổng 8765.
- Tạo Cloudflare Tunnel có hostname riêng cho mỗi máy. Dùng Cloudflare Access Service Auth policy giới hạn service token tương ứng. URL của mỗi monitor phải là HTTPS và kết thúc bằng /health.

## 2. Cloudflare Workers
Kết nối repository này trong Workers & Pages, chọn Worker name dexter-auto, root repository, deploy command `npx wrangler@4 deploy` hoặc chạy lệnh đó từ máy đã xác thực Cloudflare. Worker yêu cầu các secret trước khi hoạt động.

Đặt Worker secrets trong Cloudflare Dashboard (Settings > Variables and Secrets), không commit vào repo:
- DASHBOARD_PASSWORD: random ASCII alphanumeric, tối thiểu 32 ký tự; username là dexter.
- WINDOWS_HEALTH_URL / VPS_HEALTH_URL: hostname HTTPS cố định, đường dẫn /health.
- WINDOWS_HEALTH_TOKEN / VPS_HEALTH_TOKEN: secret monitor tương ứng.
- WINDOWS_ACCESS_ID / VPS_ACCESS_ID: Access service token Client ID tương ứng.
- WINDOWS_ACCESS_SECRET / VPS_ACCESS_SECRET: Access service token Client Secret tương ứng.

Nếu thiếu cấu hình thì Worker trả 503 hoặc hiển thị chưa cấu hình, không mở quyền truy cập mặc định. Browser xác thực Basic Auth qua HTTPS, có thể bổ sung Access cho Worker sau khi cấu hình. Nếu dùng Access ở phía trước Worker, bảo đảm Access không thay đổi Authorization Basic Auth gửi đến Worker. Không chia sẻ URL hoặc mật khẩu với người ngoài.

## 3. Kiểm thử
`node --test cloudflare/worker.test.mjs`
`python -m unittest discover -s monitor -v`

Chưa deploy tài khoản Cloudflare thật, chưa chạy CI GitHub thật. Không thay đổi file nghiệp vụ gốc. Không có automatic deployment nào được bật bởi việc push module này; kết nối Cloudflare Git là bước riêng.

Tài liệu chính thức:
- https://developers.cloudflare.com/workers/wrangler/configuration/
- https://developers.cloudflare.com/workers/configuration/secrets/
- https://developers.cloudflare.com/cloudflare-one/access-controls/applications/http-apps/authorization-cookie/cors/
