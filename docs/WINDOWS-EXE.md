# DEXTER • Windows 64-bit

1. Thoát bản DEXTER cũ đang hiện cửa sổ. Giữ nguyên thư mục dữ liệu.
2. Giải nén và mở DEXTER.exe mới. Trang điều khiển tự mở trên trình duyệt.
3. Vào Cài đặt → API Telegram. Nhập API ID và API Hash một lần. Khi thấy “Đã lưu trên backend”, chọn Đăng nhập Telegram rồi dùng QR hoặc số điện thoại.
4. Đóng tab khi dùng xong. Backend tiếp tục chạy. Muốn mở lại trang, nhấn DEXTER.exe lần nữa.
5. Để thoát hẳn, chọn Dừng backend ở cuối trang. Khi mở lại DEXTER, ứng dụng thử kết nối lại các phiên còn hiệu lực.

Không cần chạy thêm ứng dụng, không cần ghép mã để đăng nhập trên máy này.
Chỉ dùng trang điều khiển có địa chỉ http://127.0.0.1:18769 trên chính máy chạy DEXTER.
Không gửi mã đăng nhập, mật khẩu, API Hash hoặc tệp .session cho người khác.

Nếu cần thay API, vào Cài đặt → API Telegram → Thay đổi API rồi chọn Lưu thay đổi.
Nếu có lỗi khởi động, xem %LOCALAPPDATA%\DexterLogin\khoi-dong.txt.

Tệp Windows chưa ký số. Trên Windows, cấu hình API được bảo vệ bằng DPAPI theo tài khoản người dùng.
