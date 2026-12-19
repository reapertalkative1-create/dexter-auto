# DEXTER · Đăng nhập và Check Live Telegram

1. Giải nén gói vào một thư mục. Windows chạy MO-SESSION.cmd. Ubuntu Desktop cần Python 3.10+, python3-venv, python3-tk và xdg-utils, chạy bash install-login.sh trong source rồi mở DEXTER-SESSION.html. Nếu dùng mã nguồn GitHub, chạy node scripts/local-manager.mjs trong thư mục mã nguồn để tạo HTML và chạy bộ cài tương ứng. Bản source cần Python với Tk và Internet để cài thư viện. Windows có thể dùng bản DexterLogin.exe chưa ký đi kèm gói thay cho Python.
2. Chọn số phiên, bấm Đăng nhập Telegram và xác nhận mở DEXTER. Lần đầu cần API ID và API Hash của ứng dụng tại https://my.telegram.org/apps. Nhập trực tiếp trong cửa sổ trên máy. Nếu chọn lưu, Windows sử dụng DPAPI, Ubuntu lưu tệp app.cfg trong thư mục riêng của người dùng. Để đặt lại API, đóng ứng dụng rồi di chuyển app.cfg ra ngoài thư mục telegram.
3. Trên Telegram điện thoại chọn Cài đặt → Thiết bị → Liên kết thiết bị. Quét QR vừa yêu cầu trên máy cá nhân. Nếu tài khoản có xác minh hai bước, nhập mật khẩu trong cửa sổ DEXTER. Không gửi ảnh QR, mật khẩu hoặc tệp phiên cho người khác.
4. Chọn đúng số phiên và bấm Check Live. Xác nhận thao tác. Cửa sổ DEXTER hiển thị LIVE và giờ kiểm tra nếu Telegram trả về chính tài khoản đã đăng nhập. Đây là trạng thái xác thực tại thời điểm kiểm tra, không kiểm tra hạn chế nhắn tin hoặc trạng thái online của người khác. Lỗi mạng không được coi là phiên đã chết.
5. Đăng xuất từng phiên khi không dùng nữa. Nếu không thể đăng xuất từ DEXTER, kiểm tra trong mục Thiết bị của Telegram. Phiên nằm trong %LOCALAPPDATA%/DexterLogin/telegram hoặc ~/.local/share/DexterLogin/telegram. Tệp phiên có quyền truy cập tài khoản. Chỉ sử dụng trên máy cá nhân. Không chia sẻ thư mục này.

## Các cửa sổ Web cũ

Có thể mở cùng lúc tối đa 6 cửa sổ trên Edge hoặc Chrome. Phiên trình duyệt và phiên QR của DEXTER độc lập. Check Live chỉ kiểm tra phiên QR đã đăng nhập từ DEXTER trên máy đang dùng. Nếu cần xem danh sách Web cũ, dùng cùng trình duyệt và đường dẫn tệp HTML hoặc chọn đúng thiết bị trên web. Các hồ sơ và tác vụ cũ vẫn được lưu, giao diện quản trị cũ đã gỡ.

## Cài đặt và gỡ

Trình cài đặt đăng ký giao thức dexter-login cho người dùng hiện tại. Chỉ chấp nhận yêu cầu do chính bạn vừa thực hiện. Nếu nâng cấp, chạy lại INSTALL-LOGIN.cmd để thay phiên bản trước. Để gỡ đăng ký, xóa riêng khóa HKEY_CURRENT_USER/Software/Classes/dexter-login hoặc tệp ~/.local/share/applications/dexter-login.desktop sau khi đăng xuất. Trên Ubuntu bỏ phần mềm trong ~/.local/share/DexterLogin sau khi kiểm tra dữ liệu cần giữ.
