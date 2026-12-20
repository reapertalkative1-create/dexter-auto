# DEXTER cho Windows x64

1. Đóng DEXTER Connect và DEXTER Login bản cũ. Giữ nguyên thư mục dữ liệu trong %LOCALAPPDATA%\\DexterLogin. Giải nén gói mới vào thư mục riêng.
2. Chạy DEXTER.exe. Một cửa sổ chứa cả phần Kết nối web và Telegram. Không cần cài Python hoặc mở thêm ứng dụng thứ hai.
3. Chọn Quét mã QR hoặc Nhập số điện thoại. Nhập API ID và API Hash của bạn trong ứng dụng nếu được hỏi. Sau khi Telegram xác nhận, chọn Mở danh sách tài khoản.
4. Để ghép nối web, bấm Mở web, tạo mã cho Windows ở Trung tâm vận hành, dán vào ô Kết nối web và chọn Kết nối. Mã dùng một lần. Khi tắt hẳn ứng dụng, lần sau cần ghép lại.
5. Nếu muốn xem tên, @username và trạng thái trên web đã ghép nối, đánh dấu ô chia sẻ. Không chia sẻ mã đăng nhập hoặc tệp phiên.

Có thể dùng Telegram trực tiếp trên máy khi chưa ghép nối. Nút Ngắt kết nối chỉ ngừng gửi trạng thái lên web. Đóng cửa sổ chính sẽ dừng cả hai chức năng và giữ lại phiên đã lưu.

DEXTER dùng cổng nội bộ 127.0.0.1:18769. Nếu cổng đang bận, kiểm tra ứng dụng cũ còn mở. Chỉ xác nhận yêu cầu đăng nhập do chính bạn tạo. Tệp Windows chưa ký Authenticode.
