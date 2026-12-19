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

## Khi nhấn Đăng nhập Telegram
- Đóng cửa sổ backend cũ, giải nén bản cập nhật và chạy MO-SESSION.cmd. Giữ nguyên thư mục dữ liệu cũ.
- Trên web, cho phép mở DEXTER rồi xác nhận yêu cầu do chính bạn khởi tạo. Nếu trình duyệt không mở ứng dụng, bấm Đăng nhập Telegram trực tiếp trong cửa sổ DEXTER trên máy.
- Lần đầu nhập thông tin ứng dụng tại cửa sổ trên máy. Quét mã QR bằng Telegram. Nếu đã có tab cũ, nhấn Ctrl+R sau khi cập nhật backend.

## Mỗi lần bấm tạo một ô mới
Nhấn + Đăng nhập Telegram để tạo ô trống. Bấm tiếp để tạo ô khác. Mỗi ô có mã định danh riêng. Chọn Mở mã QR ở ô muốn đăng nhập, sau đó đối chiếu mã trên ô với tiêu đề cửa sổ DEXTER trên máy. Nhập API ID và API Hash riêng trong cửa sổ tương ứng nếu được hỏi. Cấu hình lưu cho từng phiên mới nằm trong thư mục config-N của phiên đó. Các tài khoản cũ giữ cách đọc cấu hình trước đây.

Chỉ quét QR do bạn vừa yêu cầu. Có thể mở ô khác trong lúc đang chờ. Để hủy thao tác, đóng cửa sổ QR tương ứng hoặc bấm Hủy trong hộp nhập. Dấu × chỉ đóng ô trên trang, không đăng xuất tài khoản. Ô trống chưa bắt đầu không tồn tại sau khi tải lại trang. Trạng thái đăng nhập chi tiết hiển thị tại trang backend trên máy. Trên Cloudflare, nút Mở mã QR chuyển yêu cầu đến trình mở DEXTER đã cài trên máy.
