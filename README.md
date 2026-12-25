# DEXTER · Điều khiển trên web

1. Thoát bản DEXTER.exe cũ nếu đang chạy (ví dụ trong Task Manager). Giữ nguyên thư mục dữ liệu.
2. Tải DEXTER.exe mới nhất tại https://github.com/reapertalkative1-create/dexter-auto/releases/download/desktop-latest/DEXTER.exe rồi chạy trên Windows x64. Backend chạy nền, hiện biểu tượng DEXTER ở khay hệ thống (góc phải thanh tác vụ, có thể nằm trong mũi tên mở rộng) và mở https://dexter-auto.finnhr.workers.dev/#manager trong trình duyệt mặc định. Nếu trình duyệt hỏi, cho phép trang này kết nối với máy của bạn.
3. Vào Cài đặt → API Telegram. Nhập API ID và API Hash một lần và chờ Đã lưu trên backend. Muốn thay API, chọn Thay đổi API → Lưu thay đổi. Tài khoản cũ có cấu hình riêng tiếp tục dùng cấu hình đó.
4. Vào Quản lý Session → Đăng nhập Telegram. Quét QR hoặc nhập số điện thoại và xác minh. Chỉ dùng tài khoản của bạn.
5. Đóng tab vẫn giữ phiên và kết nối; DEXTER vẫn nằm ở khay hệ thống. Nhấp vào biểu tượng DEXTER ở khay để mở lại bảng điều khiển trong trình duyệt; chuột phải vào biểu tượng để chọn **Mở bảng điều khiển** hoặc **Thoát DEXTER**. Nếu trình duyệt chặn bộ nhớ của khung nhúng hoặc backend đã khởi động lại, nhấp biểu tượng ở khay hoặc chạy DEXTER.exe một lần nữa.

## Hoạt động

Trang web và backend cần chạy trên cùng máy. Trang chỉ hiển thị phần điều khiển qua khung nhúng được giới hạn theo tên miền. Cổng 18769 chỉ nhận yêu cầu nội bộ. Không mở cổng ra Internet. Không cần gõ địa chỉ IP hoặc ghép mã giám sát để đăng nhập Telegram.

DEXTER mở trang bằng liên kết ghép tạm thời dùng một lần, hiệu lực 3 phút. Không chia sẻ liên kết mở ban đầu. Mã nằm sau dấu # và được trang xóa trước khi chuyển vào khung nhúng. Khóa điều khiển trong bộ nhớ trình duyệt chỉ có hiệu lực tới khi backend dừng. Không chia sẻ tệp phiên. Trên máy dùng chung, hãy đóng DEXTER.exe sau khi dùng.

Danh sách hỗ trợ tới 50000 tài khoản, tải theo trang 100 tài khoản với tìm kiếm, lọc trạng thái và lọc theo nhãn trên backend. Ngoài đăng nhập bằng QR hoặc số điện thoại, panel còn nhận tệp phiên `.session` của DEXTER hoặc Telethon: chọn một hoặc nhiều tệp, DEXTER kiểm tra rồi tự đăng nhập từng tệp, điền tên và gắn phiên vào chỗ trống, lưu ở backend như một lượt đăng nhập bình thường. Tệp nào lỗi vẫn hiện trong danh sách kèm lý do, các tệp còn lại vẫn được nhập (tối đa 1000 tệp mỗi lượt, gửi lên theo lô 200 tệp); tệp phiên do Telethon mới hơn tạo ra (có cột `tmp_auth_key`) được tự chuyển về định dạng mà bản này đọc được trước khi đăng nhập; tệp không hiệu lực không bao giờ ghi đè phiên đang có và lượt nhập dừng được giữa chừng. Trong panel có thể chọn nhiều tài khoản để Kiểm tra, Kết nối, Tạm dừng hoặc Xoá hàng loạt: tích bao nhiêu chạy bấy nhiêu trong một lượt, không cắt ở một con số cố định (4 tác vụ song song), kèm đổi tên hiển thị và gắn nhãn nhóm. Nút **Chọn theo bộ lọc** lấy toàn bộ tài khoản khớp bộ lọc trên mọi trang, không chỉ 100 dòng đang hiển thị. Nút **Check spam (@SpamBot)** mở một bản sao tạm của tệp phiên, đọc tài khoản rồi gửi đúng một tin `/start` cho **@SpamBot** và đọc câu trả lời của chính Telegram, nên phát hiện được cả trường hợp bị hạn chế gửi mà tài khoản không có cờ công khai nào. Kết quả phân loại **Sạch**, **Chờ giới hạn** (FloodWait kèm số phút còn lại), **Spam / bị giới hạn gửi** (kèm nguyên văn lý do và ngày gỡ do @SpamBot nêu), **Bị khoá**, **Đã xoá**, **Thu hồi** hoặc **Lỗi kiểm tra**. Vì mỗi tài khoản gửi một tin, bước này chạy 3 luồng và nghỉ 8 giây giữa hai lượt hỏi; tài khoản đang bị FloodWait sẽ được đánh dấu chờ và không bị hỏi liên tục. Kết quả lưu lại trong danh sách và lọc được theo nhóm Sạch / Spam / Die. Kiểm tra không tự xoá tài khoản, và không giữ kết nối sau khi xong. Xoá chỉ gỡ tài khoản và tệp phiên trên máy này; Telegram trên điện thoại vẫn đăng nhập bình thường, và đăng nhập lại sẽ thêm tài khoản trở lại. Mỗi tài khoản cần một phiên Telegram riêng. Tệp phiên tương đương mật khẩu: chỉ nhập tệp của chính bạn, không chia sẻ và không tải lên nơi khác; số phiên kết nối đồng thời phụ thuộc mạng, CPU và RAM của máy. Tài khoản đã tạm dừng không được tự kết nối lại khi mở DEXTER.

API và phiên Telegram ở thư mục %LOCALAPPDATA%\DexterLogin\telegram. Windows bảo vệ cấu hình bằng DPAPI. Tệp phiên Telethon vẫn cần giữ bí mật. Trên Ubuntu, cấu hình lưu trong ~/.local/share/DexterLogin/telegram/app.cfg với quyền 0600, không mã hóa. OTP và mật khẩu hai bước chỉ dùng để xác minh. DEXTER không gửi các giá trị này lên Worker. Tùy chọn đồng bộ tên và trạng thái ở phần giám sát hoạt động riêng.

## Proxy

Nút **Proxy** cạnh nút nhập tệp phiên mở bảng proxy. Chọn tệp `proxy.txt` (tối đa 1 MB, 20000 dòng) rồi **Nhập proxy**: mỗi dòng một proxy, nhận cả `socks5://user:pass@host:port`, `socks5://host:port`, `host:port:user:pass`, `host:port`, `socks4://` và `http://`; dòng trùng bị bỏ qua và dòng sai hiện kèm số dòng. Mật khẩu được mã hoá bằng DPAPI trong `accounts.sqlite` và không bao giờ gửi lại ra màn hình. Sau khi nhập, DEXTER tự kiểm tra từng proxy (8 luồng): mở một kết nối TCP qua proxy tới máy chủ web công khai để lấy **IP thoát** và **độ trễ**, proxy chậm hơn 2,5 giây bị đánh dấu *Sống · chậm*, proxy lỗi bị gạch tên và ghi lý do. Thanh tiến trình chạy trong lúc kiểm tra và nút **Dừng kiểm tra** dừng giữa chừng. Trước mỗi lượt đăng nhập, nhập tệp, kết nối hoặc check @SpamBot, DEXTER tự chọn một proxy **sống** chưa dùng cho tài khoản khác, mở thử tới Telegram rồi mới để phiên đăng nhập; proxy hỏng bị đánh dấu chết và thử proxy kế tiếp. Nút **Gán cho tài khoản đang chọn** chia đều các proxy sống cho nhóm tài khoản đã chọn và giữ nguyên cách gán cho các lần sau; **Xoá tất cả proxy** gỡ cả pool lẫn cách gán. Nếu cả pool đều chết, DEXTER báo rõ trên trang và vẫn cho đăng nhập bằng mạng trực tiếp thay vì khoá tài khoản.

Nếu khởi động thất bại, xem %LOCALAPPDATA%\DexterLogin\khoi-dong.txt. Bản Windows chưa ký số. Tham số --background khởi động nền, chỉ hiện biểu tượng ở khay hệ thống. Mở DEXTER.exe bình thường để mở ngay bảng điều khiển và cấp quyền cho một tab web. Trong Cài đặt có công tắc **Tự khởi động cùng Windows**. Chạy DEXTER.exe lần nữa khi bản cũ đang chạy sẽ mở thêm một tab bảng điều khiển thay vì chạy hai backend.

## Xây dựng và kiểm thử

Trên Ubuntu Desktop chạy `bash START-CONNECT.sh`. Trên Windows x64 dùng Python 3.12 và Node.js 22. Có thể chạy trực tiếp từ mã nguồn bằng `pythonw login/control/launcher.py` sau khi cài thư viện.

    python -m pip install -r requirements-build.txt
    python -m unittest discover -s tests -v
    python tests/check_web.py
    node --test cloudflare/*.test.mjs
    python scripts/build_windows.py

Kết quả Windows ở dist/DEXTER.exe. Các bài kiểm thử đăng nhập dùng Telegram mô phỏng. Xem [hướng dẫn triển khai](docs/DEPLOY.md).
