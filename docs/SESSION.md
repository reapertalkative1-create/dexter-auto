# DEXTER • Backend chạy nền cho Windows x64

## Cài đặt → API Telegram

Mở DEXTER.exe và nhập API ID và API Hash của ứng dụng trên trang điều khiển cục bộ. Khi cả hai đúng định dạng, DEXTER tự lưu sau 0,7 giây và hiện **Đã lưu trên backend**. Telegram xác minh thông tin khi bạn đăng nhập. Dùng **Thay đổi API → Lưu thay đổi** nếu cần sửa.

Đăng nhập bằng QR hoặc số điện thoại. Sau khi đăng xuất, mở lại máy hoặc thêm tài khoản, cấu hình vẫn được dùng lại dưới cùng tài khoản hệ điều hành. Không cần ghép nối web. Trên Ubuntu Desktop, dùng `bash START-CONNECT.sh` từ mã nguồn GitHub. Ubuntu lưu cấu hình tại `~/.local/share/DexterLogin/telegram/app.cfg` với quyền 0600, không mã hóa.

## Vận hành

- Chạy DEXTER.exe một lần. Tiến trình chạy dưới tài khoản Windows hiện tại, không có cửa sổ Tk hay console. DEXTER tự mở trình duyệt mặc định vào trang quản lý. Nhấn lại EXE để trở về trang điều khiển đang dùng. Nếu đã tắt trình duyệt mặc định, hãy chọn lại ứng dụng mặc định cho HTTP trong Windows.
- Không tự cài dịch vụ, không tự khởi động cùng Windows. Sau khi khởi động lại máy, chạy lại EXE. Đóng tab không dừng backend. Chọn Dừng backend để ngắt kết nối và giữ các phiên. Nút Tạm dừng giữ trạng thái tài khoản cho tới khi chọn Kết nối. Đăng xuất yêu cầu xác nhận và thu hồi phiên tương ứng khi Telegram chấp nhận.
- DEXTER thử khôi phục những phiên còn hiệu lực khi khởi động. Nếu Telegram thu hồi phiên, dùng Đăng nhập để xác minh lại. Nếu mất mạng lúc khởi động, chọn Kết nối sau khi mạng trở lại.
- Giao diện cục bộ dùng cổng 18769. EXE mở trang với khóa điều khiển riêng cho lần chạy và xóa khóa khỏi thanh địa chỉ. Khóa điều khiển tạm ở sessionStorage của tab nhằm cho phép F5. Nếu chỉ gõ địa chỉ hoặc mở một tab khác không có khóa, hãy chạy lại EXE. Không chia sẻ đường dẫn mở ban đầu.
- API ID, API Hash và phiên Telethon được giữ ở backend. Trang web gửi đầu vào để xác minh trên loopback. Mã OTP và mật khẩu hai bước không được ứng dụng lưu ra tệp. Trình quản lý mật khẩu của trình duyệt có thể đưa ra đề nghị ghi nhớ riêng.
- Dữ liệu cũ nằm tại %LOCALAPPDATA%\DexterLogin\telegram. Giữ nguyên cả thư mục khi nâng cấp. Phiên Telethon là tệp SQLite nhạy cảm, không cung cấp cho người khác. Trên Windows, cấu hình API và khóa ghép web dùng DPAPI theo tài khoản Windows. Tệp .session giữ định dạng Telethon cũ. Các cấu hình API riêng còn dùng được sẽ được ưu tiên. Nếu các API riêng giống nhau và chưa có cấu hình chung, DEXTER dùng lại cho tài khoản mới.
- Tùy chọn Đồng bộ trạng thái lên web giữ mã ghép ở backend tới khi hết hạn hoặc bị thu hồi. Phần web Cloudflare chỉ theo dõi thiết bị và có thể yêu cầu mở tab điều khiển cục bộ trên cùng máy. Chỉ gửi thông tin hiển thị tài khoản nếu bạn bật chia sẻ. Không truyền phiên, QR, API Hash, OTP hay 2FA tới Worker. Trình duyệt có thể yêu cầu quyền truy cập mạng cục bộ khi bắt đầu từ Worker. Luôn có thể vào bằng EXE. Gói không tự triển khai Cloudflare.
- Tệp Windows tự dựng chưa ký số. Chi tiết triển khai web có trong [hướng dẫn cài đặt](DEPLOY.md).

