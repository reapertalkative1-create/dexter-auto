# DEXTER — Kết nối bằng mã từ web
1. Mở https://dexter-auto.finnhr.workers.dev/ và chọn Windows hoặc VPS, nhấn Tạo mã kết nối.
2. Mở DEXTER.exe (Windows) hoặc bash START-CONNECT.sh (Ubuntu, cần Python 3.10+). Dán mã và nhấn Kết nối. Không cần nhập URL, secret HEX 64 ký tự hoặc chạy SETUP.
3. Giữ ứng dụng chạy. Web tự đọc trạng thái, CPU/RAM và độ trễ TCP. Mỗi mã dùng một lần, hết hạn 10 phút; phiên tự gia hạn khi hoạt động. Nếu đóng ứng dụng, tạo mã mới khi mở lại. Ngắt trên web thu hồi quyền agent ngay. Ngắt trên ứng dụng chỉ dừng gửi dữ liệu.
4. Backend DEXTER gốc vẫn chạy riêng ở cổng 8765. Đây là giám sát chỉ đọc, không chứa hoặc mở từ xa chức năng Telegram, proxy hay SSH.

Cloudflare Workers: deploy từ main, npx wrangler@4 deploy. Migration v2-invites tạo binding INVITE_DEVICES. Không cần BACKEND_ENROLL_TOKEN cho luồng mới. API cũ vẫn tương thích, không công khai secret. Mỗi phiên mới được cách ly bằng mã ngẫu nhiên, token browser/agent riêng; có giới hạn tạo mã và thời hạn lưu. Không cần Tunnel. Nếu Cloudflare trả 403, kiểm tra Access/WAF, không vượt qua chính sách.

Windows: GitHub Actions Build DEXTER Windows EXE tạo DEXTER.exe duy nhất (không ký Authenticode), cùng hướng dẫn và SHA256 trong ZIP. Kiểm thử chạy dữ liệu giả, không chứng minh kết nối Cloudflare thật.

## Lỗi 403 từ workers.dev
Cloudflare Browser Integrity Check có thể từ chối User-Agent Python urllib mặc định (1010). Client khai báo tên ứng dụng thật DEXTER-Connect theo https://developers.cloudflare.com/support/troubleshooting/http-status-codes/cloudflare-1xxx-errors/error-1010/. Không giả mạo trình duyệt, không vô hiệu hóa WAF. Nếu vẫn lỗi, xem CF-Ray trong thông báo và kiểm tra Access/Cloudflare logs. Không chia sẻ mã kết nối.

## Tải ứng dụng Windows từ web
Nút Tải backend Windows trỏ tới artifact đã build: https://github.com/reapertalkative1-create/dexter-auto/actions/runs/49762602082/artifacts/16980219245. Artifact này hết hạn ngày 15/01/2027; GitHub có thể yêu cầu đăng nhập. Nếu hết hạn, xem https://github.com/reapertalkative1-create/dexter-auto/actions/workflows/windows-exe.yml để tải artifact của lượt build thành công mới nhất. Đây là ứng dụng kết nối giám sát, không phải toàn bộ backend nghiệp vụ.

## Trạng thái kết nối
Windows và VPS có thể ghép nối đồng thời, độc lập. Kết nối online nghĩa là Cloudflare nhận heartbeat trong 90 giây; không phụ thuộc việc cổng 8765 đang mở. Nếu cổng đó chưa mở, web và EXE hiển thị riêng là chưa phát hiện dịch vụ nghiệp vụ. Điều này không kích hoạt backend nghiệp vụ, cũng không xác nhận chức năng Telegram hoạt động. Giữ thiết bị bật, có Internet và agent đang chạy; phiên tự gia hạn khi hoạt động như trước. Khi mất heartbeat hoặc hết phiên, trạng thái phản ánh đúng tình trạng, không giả lập online.

## Multi-backend
Trung tâm vận hành cho phép lưu tối đa 50 kết nối giám sát độc lập trong một trình duyệt. Tạo mã mới không thu hồi máy khác. Chọn Windows/VPS, đặt tên tùy chọn, tạo mã rồi nhập vào agent hiện có. Danh sách và quyền xem riêng được lưu trong localStorage của trình duyệt; không chia sẻ danh sách giữa máy/trình duyệt. Không sử dụng trên trình duyệt dùng chung. Phiên tự gia hạn khi hoạt động, mã 10 phút; giữ giới hạn tạo mã của Worker (5 mã/10 phút/IP). Xóa thiết bị thu hồi kết nối tương ứng. Không có API nghiệp vụ từ xa.

## Gia hạn kết nối
Không còn giới hạn cố định 24 giờ cho luồng mã từ web. Phiên có thời hạn không hoạt động 30 ngày, tự gia hạn bằng heartbeat xác thực (ghi gia hạn mỗi 7 ngày). Mã chưa dùng vẫn hết hạn 10 phút. Agent giữ token trong RAM và thử lại sau 30 giây khi mất mạng; khi đóng tiến trình vẫn cần ghép nối lại. Phiên cũ còn hiệu lực được gia hạn khi heartbeat tiếp theo đến; phiên đã hết hạn không được khôi phục. Xóa trên web thu hồi ngay. Không thay đổi phạm vi giám sát chỉ đọc.

## Workspace pages
Forward is a manual draft using Telegram share URL. Connection logs are held only in the current web tab (500 entries). Network diagnostic measures the same-origin HTTPS Worker and existing device telemetry, not arbitrary proxy connections. Profile counts are optional: on Windows select the original DEXTER data directory in Connect; on VPS set DEXTER_PROFILE_DATA_DIR to the local original data directory before starting the agent. Only counts are transmitted. Original profile edits, Telegram login and proxy checks are not remotely enabled. The monitor does not start the original local service.

## Administrative workspace
In Quản lý Session select a claimed device and load its independent administrative records. Worker stores aliases and manual checklist tasks in its device Durable Object; no Telegram credentials or machine commands. Maximum 50 each; optimistic revision checks prevent lost updates. JSON backup/restore includes records only, excludes device tokens. Deleting a device deletes its workspace. FORWARD remains manual sharing, network diagnostic is same-origin HTTPS telemetry, logs are connection events. This is not a remote Telegram automation backend.
