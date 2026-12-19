# DEXTER · Danh sách tài khoản Telegram

## Windows
Giải nén và chạy MO-SESSION.cmd. Đóng ứng dụng DEXTER Login cũ trước khi cập nhật. Gói đầy đủ có DexterLogin.exe chưa ký, không cần cài Python. Nếu tự chạy mã nguồn, cài Node.js 22 và Python 3.10 trở lên có Tk.

## Ubuntu Desktop
Cần Python 3.10+, python3-venv, python3-tk và xdg-utils. Với mã nguồn GitHub cần thêm Node.js 22. Chạy bash install-login.sh trong source. Những lần sau chạy ~/.local/share/DexterLogin/venv/bin/python -I ~/.local/share/DexterLogin/launcher.py. Cần giao diện đồ họa để xác nhận QR.

## Đăng nhập và quản lý
1. Backend mở danh sách ở http://127.0.0.1:18769 trên chính máy đang chạy. Dùng nút Mở danh sách tài khoản nếu đã đóng tab. Không mở cổng này ra Internet.
2. Nhấn Đăng nhập Telegram. Nhập API ID và API Hash của bạn từ https://my.telegram.org/apps trong cửa sổ DEXTER khi được hỏi. Tùy chọn lưu dùng DPAPI trên Windows hoặc tệp riêng của người dùng trên Ubuntu. Dùng Telegram điện thoại → Thiết bị → Liên kết thiết bị để quét mã vừa yêu cầu. Nếu có mật khẩu hai bước, nhập trong cửa sổ DEXTER.
3. Tên và @username hiện sau khi Telegram xác nhận. Đăng nhập từng tài khoản, tối đa 50 vị trí phiên. Có thể tìm tên và lọc theo trạng thái. Phiên từ bản QR cũ chưa biết tên sẽ hiện số thứ tự. Chọn Đăng nhập để xác nhận lại. Các phiên Telegram Web cũ không chuyển sang backend.
4. Check Live xác nhận phiên với Telegram và cập nhật thời gian. Tạm dừng ngắt kết nối nhưng giữ phiên. Kết nối mở lại phiên đã lưu. Đăng xuất yêu cầu xác nhận trên máy và chỉ gỡ tài khoản khỏi danh sách khi Telegram xác nhận.
5. Đóng tab không dừng backend. Đóng cửa sổ backend sẽ ngắt các kết nối. Khi khởi động lại, bấm Kết nối cho tài khoản muốn chạy. Không có tác vụ gửi tin tự động.

## Dữ liệu
Phiên và danh sách SQLite nằm trong %LOCALAPPDATA%/DexterLogin/telegram trên Windows hoặc ~/.local/share/DexterLogin/telegram trên Ubuntu. Không chia sẻ thư mục này, mã QR, OTP hoặc mật khẩu. Dùng máy và tài khoản hệ điều hành riêng. Kiểm tra mục Thiết bị của Telegram để thu hồi phiên khi cần. Việc bỏ hai khối giao diện không xóa dữ liệu trình duyệt cũ.

## Xem từ web đã ghép nối
Triển khai Worker mới từ source với npx wrangler@4 deploy trong tài khoản được phép. Nếu muốn xem tên và trạng thái từ xa, mở windows/DEXTER.exe trên cùng máy backend, bật Chia sẻ tên, @username và trạng thái rồi ghép mã. Ubuntu có thể chạy DEXTER_SHARE_ACCOUNTS=1 bash START-CONNECT.sh. Tùy chọn mặc định tắt. Thông tin chia sẻ gồm tên, username, số thứ tự, trạng thái, thời điểm kiểm tra. Worker lưu bản cập nhật gần nhất và chỉ hiển thị cho trình duyệt ghép nối khi máy còn kết nối. Tắt chia sẻ và chờ lần cập nhật tiếp theo để xóa danh sách khỏi bản ghi kết nối. Không gửi tệp phiên hay mã đăng nhập. Thao tác quản lý thực hiện trên máy chạy backend. Nút trên web chỉ mở backend cài ở chính máy đang duyệt.

## Dùng hai nút đăng nhập

1. Trên Windows, chạy MO-SESSION.cmd trong gói đầy đủ hoặc giải nén gói DEXTER-Telegram-Client rồi mở DexterLogin.exe. Cửa sổ DEXTER Login có hai nút Quét mã QR và Nhập số điện thoại. Có thể dùng trực tiếp cả khi trình duyệt không mở ứng dụng. DEXTER Connect (windows/DEXTER.exe) chỉ giám sát và chia sẻ trạng thái.
2. Trên trang Quản lý Session, nhấn + Đăng nhập Telegram. Chọn cách đăng nhập. Nếu trình duyệt hỏi quyền truy cập mạng cục bộ, bạn có thể cho phép để kết nối ứng dụng trên máy này. Chỉ bấm Tiếp tục trong DEXTER Login nếu bạn vừa gửi yêu cầu.
3. Nhập thông tin ứng dụng nếu được hỏi. Quét QR hoặc nhập số có mã quốc gia, mã Telegram và mật khẩu xác minh hai bước nếu có. Chỉ nhập tại cửa sổ ứng dụng trên máy. Đóng cửa sổ QR hoặc bấm Hủy để hủy đăng nhập. Dấu × trên web chỉ đóng bảng chọn.
4. Nếu không kết nối được, kiểm tra ứng dụng đang mở trên cùng máy. Nếu chỉ có DEXTER Connect, tải thêm DEXTER Login. Nếu đã cài bằng MO-SESSION.cmd có thể chọn Mở ứng dụng đã cài. Khi trình duyệt chặn, dùng trực tiếp hai nút của DexterLogin.exe. Xem kết quả và danh sách bằng Mở danh sách tài khoản.

## Kết nối web

Ứng dụng chỉ lắng nghe tại 127.0.0.1 trên cổng 18769. Cầu nối dành cho https://dexter-auto.finnhr.workers.dev chỉ cho phép yêu cầu xác nhận trên máy và đọc trạng thái của yêu cầu theo mã ngẫu nhiên. Không chuyển QR, mã xác thực, mật khẩu, nội dung phiên hoặc danh sách tài khoản qua cầu nối. Các trang dùng tên miền khác có thể đăng nhập trực tiếp trong ứng dụng.
