# Deploy DEXTER AUTO Web Monitor

## Phạm vi
Đây là module giám sát chỉ đọc, không phải bản di chuyển toàn bộ frontend DEXTER. DEXTER gốc (DEXTER-PLAYWRIGHT-CI-FULL) vẫn chạy riêng ở 127.0.0.1:8765. Module không đọc database, Session, OTP, API ID/Hash và không gọi API nghiệp vụ. Trạng thái online chỉ xác nhận cổng TCP đang mở, không xác nhận tài khoản Telegram hoặc chức năng bên trong đang hoạt động.

## Giao diện web
Giao diện public dùng bố cục sidebar, palette sáng/tối, công tắc ngày/đêm và các mục điều hướng của workspace local. Trang Tổng quan, Trung tâm vận hành (trạng thái) và Cài đặt giao diện chạy trên web. Các mục Session, Forward, Proxy Diagnostic, Ubuntu VPS và nhật ký nghiệp vụ dẫn về workspace riêng; không có API nghiệp vụ được mở qua Worker.

## 1. Windows và Ubuntu VPS
- Chạy DEXTER gốc như trước.
- Tạo secret ngẫu nhiên chữ/số ít nhất 32 ký tự, mỗi máy dùng một secret riêng. Đặt biến môi trường DEXTER_HEALTH_TOKEN bằng secret đó trong tiến trình monitor. Không commit secret.
- Chạy `python monitor/health.py` (Windows) hoặc `python3 monitor/health.py` (Ubuntu).
- Monitor chỉ nghe 127.0.0.1:8766. Chỉ cấu hình Tunnel tới cổng 8766; tuyệt đối không cấu hình tới cổng 8765.
- Tạo Cloudflare Tunnel có hostname riêng cho mỗi máy. Dùng Cloudflare Access Service Auth policy giới hạn service token tương ứng. URL của mỗi monitor phải là HTTPS và kết thúc bằng /health.

## 2. Cloudflare Workers
Kết nối repository này trong Workers & Pages, chọn Worker name dexter-auto, root repository, deploy command `npx wrangler@4 deploy` hoặc chạy lệnh đó từ máy đã xác thực Cloudflare. Dashboard mở trực tiếp không cần đăng nhập; chỉ kết nối monitor cần secret.

Đặt Worker secrets trong Cloudflare Dashboard (Settings > Variables and Secrets), không commit vào repo:
- WINDOWS_HEALTH_URL / VPS_HEALTH_URL: hostname HTTPS cố định, đường dẫn /health.
- WINDOWS_HEALTH_TOKEN / VPS_HEALTH_TOKEN: secret monitor tương ứng.
- WINDOWS_ACCESS_ID / VPS_ACCESS_ID: Access service token Client ID tương ứng.
- WINDOWS_ACCESS_SECRET / VPS_ACCESS_SECRET: Access service token Client Secret tương ứng.

Trang web và tài nguyên giao diện mở công khai, không cần username/password. Ai có URL cũng có thể xem trạng thái TCP và độ trễ khi monitor được cấu hình. Nếu thiếu cấu hình backend, riêng API status trả 503 và giao diện hiển thị chưa cấu hình. Giữ xác thực giữa Worker và monitor; không mở API nghiệp vụ ra Internet. Có thể xóa biến DASHBOARD_PASSWORD cũ nếu đã tạo, vì Worker không còn sử dụng.

## 3. Kiểm thử
`node --test cloudflare/worker.test.mjs`
`python -m unittest discover -s monitor -v`

Chưa deploy tài khoản Cloudflare thật, chưa chạy CI GitHub thật. Không thay đổi file nghiệp vụ gốc. Không có automatic deployment nào được bật bởi việc push module này; kết nối Cloudflare Git là bước riêng.

Tài liệu chính thức:
- https://developers.cloudflare.com/workers/wrangler/configuration/
- https://developers.cloudflare.com/workers/configuration/secrets/
- https://developers.cloudflare.com/cloudflare-one/access-controls/applications/http-apps/authorization-cookie/cors/
