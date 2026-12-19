# DEXTER · Mở nhiều phiên Telegram Web

## Windows

1. Giải nén toàn bộ gói vào thư mục cố định. Cần Python 3.10 trở lên có Tk và Microsoft Edge hoặc Google Chrome.
2. Chạy source/INSTALL-LOGIN.cmd một lần bằng tài khoản Windows đang dùng. Trình cài đăng ký liên kết dexter-login cho người dùng hiện tại.
3. Mở source/DEXTER-SESSION.html trong Edge hoặc Chrome. Bản cục bộ dùng được độc lập với Cloudflare và DEXTER.exe. Nếu tự tải mã từ GitHub, chạy node scripts/local-manager.mjs từ thư mục mã nguồn để tạo tệp HTML.
4. Thêm một bí danh cho mỗi tài khoản. Chọn các ô bên trái rồi bấm Mở Telegram. Xác nhận mở ứng dụng và số cửa sổ. Tối đa 6 cửa sổ mỗi lượt. Khi thiết lập lần đầu, có thể mở lần lượt để dễ phân biệt tài khoản.
5. Xác nhận từng tài khoản trong Telegram Web. Chỉ quét mã trên trang web.telegram.org. Lần sau hãy chọn lại đúng các bí danh để mở các phiên còn hiệu lực. DEXTER không kiểm tra trạng thái đăng nhập bên trong Telegram.

## Ubuntu Desktop

Cần Python 3, python3-tk, xdg-utils, Chrome hoặc Edge và môi trường đồ họa. Trong thư mục source chạy bash install-login.sh rồi mở DEXTER-SESSION.html. Không hỗ trợ máy chủ chỉ có dòng lệnh hoặc điện thoại để mở nhiều cửa sổ riêng biệt.

## Lưu trữ

Bản HTML và bản Cloudflare có danh sách riêng. Nếu dùng web đã triển khai, ghép thiết bị rồi chọn Tải dữ liệu. Telegram luôn mở trên máy đang duyệt web. Danh sách cục bộ phụ thuộc trình duyệt và đường dẫn tệp. Sao lưu JSON trước khi đổi thư mục hoặc xóa dữ liệu trình duyệt. JSON chỉ có bí danh và công việc. Chỉ phục hồi tệp bạn tin cậy vì ID cũ sẽ nối lại với hồ sơ trình duyệt cũ trong cùng không gian.

Mỗi hồ sơ dùng dữ liệu trình duyệt riêng dưới %LOCALAPPDATA%\\DexterLogin hoặc ~/.local/share/DexterLogin. Đổi tên giữ nguyên phiên. Xóa bí danh, gỡ trình mở hoặc ngắt kết nối thiết bị không đăng xuất Telegram. Hãy đăng xuất trong Telegram trước khi xóa hồ sơ hoặc bàn giao máy. Không chia sẻ thư mục trình duyệt.

Để gỡ đăng ký trên Windows, xóa khóa HKEY_CURRENT_USER\\Software\\Classes\\dexter-login do trình cài tạo. Trên Ubuntu, gỡ tệp ~/.local/share/applications/dexter-login.desktop. Có thể gỡ riêng launcher.py sau khi gỡ đăng ký.
