# Quản lý Session

## Mở DEXTER

Trên Windows, chạy DEXTER.exe từ thư mục đã giải nén. Trên Ubuntu Desktop, chạy bash START-CONNECT.sh. Cả hai dùng một cửa sổ với phần Kết nối web phía trên và các nút Telegram phía dưới. Không cần ghép nối web để sử dụng Telegram trên máy.

## Đăng nhập

1. Nhấn Quét mã QR hoặc Nhập số điện thoại ngay trên cửa sổ DEXTER. Nếu thao tác từ trang Quản lý Session của website, mở DEXTER trên cùng máy, chọn phương thức và xác nhận Tiếp tục trong cửa sổ ứng dụng.
2. Nhập API ID và API Hash của bạn từ https://my.telegram.org/apps nếu được hỏi. Chỉ nhập thông tin xác thực tại máy chạy DEXTER.
3. Dùng Telegram trên điện thoại → Thiết bị → Liên kết thiết bị để quét QR. Với cách nhập tay, dùng số có mã quốc gia, mã Telegram và mật khẩu xác minh hai bước nếu có. Đóng QR hoặc bấm Hủy để dừng.
4. Sau khi xác nhận, chọn Mở danh sách tài khoản. Trang quản lý trên máy chạy tại http://127.0.0.1:18769. Có thể đóng tab mà vẫn giữ ứng dụng hoạt động. Mở lại hộp thoại để thêm tài khoản tiếp theo.
5. Check Live kiểm tra phiên. Tạm dừng giữ lại dữ liệu. Kết nối mở phiên đã lưu. Đăng xuất yêu cầu xác nhận và gỡ tài khoản sau khi Telegram xác nhận. Tối đa 50 vị trí phiên.

## Xem trên web

Chọn Mở web trong DEXTER. Tạo mã ở Trung tâm vận hành, dán vào ứng dụng rồi bấm Kết nối. Khi bật chia sẻ, DEXTER gửi tên, username, số thứ tự, trạng thái và thời điểm kiểm tra cho web đã ghép nối. Tắt chia sẻ để xóa danh sách khi cập nhật tiếp theo thành công. Nút Ngắt kết nối chỉ dừng liên kết web. Nếu trình duyệt chặn kết nối mạng cục bộ, dùng hai nút đăng nhập trong DEXTER.

## Dữ liệu

Trên Windows, dữ liệu vẫn nằm tại %LOCALAPPDATA%\\DexterLogin\\telegram. Trên Ubuntu, dữ liệu nằm tại ~/.local/share/DexterLogin/telegram. Không xóa hoặc chia sẻ thư mục này. Phiên và mật khẩu không được gửi cho Worker. Đóng DEXTER sẽ dừng kết nối, giữ lại các phiên đã lưu. Sau khi khởi động lại, chọn Kết nối bên tài khoản muốn dùng.
