# DEXTER · Điều khiển trên máy

Cửa sổ riêng của DEXTER là bảng điều khiển backend: bật/tắt tự khởi động, ghép mã với trang web, xem nhanh số liệu và gỡ cài đặt. Trang quản lý đầy đủ (tài khoản, phiên, proxy, chuyển tiếp) mở trong trình duyệt của bạn bằng một nút trong cửa sổ. Dữ liệu nằm trên máy bạn, backend chỉ nhận yêu cầu nội bộ.

1. Thoát bản DEXTER.exe cũ nếu đang chạy (ví dụ trong Task Manager). Giữ nguyên thư mục dữ liệu.
2. Tải DEXTER.exe mới nhất tại https://github.com/reapertalkative1-create/dexter-auto/releases/download/desktop-latest/DEXTER.exe rồi chạy trên Windows x64. DEXTER mở cửa sổ điều khiển riêng của mình (trong khung WebView2 của Windows), không cần mở trình duyệt. Cửa sổ hiện tình trạng backend: số tài khoản, số phiên đang kết nối, proxy sống, phiên bản. Backend chạy nền và biểu tượng DEXTER nằm ở khay hệ thống (góc phải thanh tác vụ, có thể nằm trong mũi tên mở rộng). Máy chưa có WebView2 Runtime (Windows 10 cài cũ) thì DEXTER tự mở bảng điều khiển trên https://dexter-auto.finnhr.workers.dev/#manager trong trình duyệt mặc định; khi đó nếu trình duyệt hỏi, cho phép trang này kết nối với máy của bạn.
3. Trong cửa sổ, bấm **Mở trang quản lý**. Bảng điều khiển đầy đủ mở trong trình duyệt của bạn với liên kết dùng một lần. Vào Cài đặt → API Telegram. Nhập API ID và API Hash một lần và chờ Đã lưu trên backend. Muốn thay API, chọn Thay đổi API → Lưu thay đổi. Tài khoản cũ có cấu hình riêng tiếp tục dùng cấu hình đó.
4. Vào Quản lý Session → Đăng nhập Telegram. Quét QR hoặc nhập số điện thoại và xác minh. Chỉ dùng tài khoản của bạn.
5. Nút X trên cửa sổ chỉ ẩn cửa sổ đi; DEXTER vẫn chạy và giữ kết nối. Nhấp vào biểu tượng DEXTER ở khay để mở lại cửa sổ, hoặc chạy DEXTER.exe một lần nữa (bản đang chạy sẽ hiện cửa sổ lên, không chạy thêm backend). Chuột phải vào biểu tượng để chọn **Mở bảng điều khiển** hoặc **Thoát DEXTER** — chỉ Thoát mới dừng backend.

## Cửa sổ điều khiển

Cửa sổ mở thẳng vào trang điều khiển backend, không phải trang quản lý tài khoản:

- **Tình trạng**: số tài khoản, số phiên đang kết nối, proxy sống trên tổng số, đã ghép nối web hay chưa.
- **Tự bật khi mở máy**: công tắc thêm hoặc gỡ mục khởi động cùng Windows (`--background`), giống công tắc trong Cài đặt.
- **Ghép nối web**: dán mã 32 ký tự tạo trên trang web rồi **Lưu mã**. Đã ghép rồi thì nút **Ghép mã khác** ngắt kết nối cũ để dán mã mới.
- **Mở trang quản lý**: mở bảng điều khiển đầy đủ trong trình duyệt mặc định của bạn.
- **Gỡ cài đặt**: hỏi xác nhận rồi tắt tự khởi động, xoá toàn bộ dữ liệu trong %LOCALAPPDATA%\DexterLogin, xoá DEXTER.exe và đóng DEXTER. Không thể hoàn tác.

## Hoạt động

Cửa sổ của DEXTER là trang điều khiển chạy trực tiếp trên địa chỉ nội bộ; trang quản lý đầy đủ mở trong trình duyệt của bạn. Trên web, trang chỉ hiển thị phần điều khiển qua khung nhúng được giới hạn theo tên miền. Cả ba đường đều đi qua cổng 18769, chỉ nhận yêu cầu nội bộ. Không mở cổng ra Internet. Không cần gõ địa chỉ IP hoặc ghép mã giám sát để đăng nhập Telegram.

Cửa sổ DEXTER nhận một liên kết ghép tạm thời dùng một lần, hiệu lực 3 phút, để đổi lấy khóa điều khiển nội bộ; nút **Mở trang quản lý** cấp cho trình duyệt một liên kết y như vậy, và trang web nhận liên kết trong khung nhúng. Không chia sẻ liên kết mở ban đầu. Mã nằm sau dấu # và được trang xóa trước khi dùng. Khóa điều khiển trong bộ nhớ của cửa sổ hoặc trình duyệt chỉ có hiệu lực tới khi backend dừng; mất khóa thì trang tự xin vé mới trên cùng máy, không cần mở lại DEXTER. Không chia sẻ tệp phiên. Trên máy dùng chung, hãy **Thoát DEXTER** từ khay hệ thống sau khi dùng.

Danh sách hỗ trợ tới 100000 tài khoản, tải theo trang 100 tài khoản với tìm kiếm, lọc trạng thái và lọc theo nhãn trên backend. Ngoài đăng nhập bằng QR hoặc số điện thoại, panel còn nhận tệp phiên `.session` của DEXTER hoặc Telethon: chọn một hoặc nhiều tệp, DEXTER kiểm tra rồi tự đăng nhập từng tệp, điền tên và gắn phiên vào chỗ trống, lưu ở backend như một lượt đăng nhập bình thường. Tệp nào lỗi vẫn hiện trong danh sách kèm lý do, các tệp còn lại vẫn được nhập (tối đa 1000 tệp mỗi lượt, gửi lên theo lô 200 tệp); tệp phiên do Telethon mới hơn tạo ra (có cột `tmp_auth_key`) được tự chuyển về định dạng mà bản này đọc được trước khi đăng nhập; tệp không hiệu lực không bao giờ ghi đè phiên đang có và lượt nhập dừng được giữa chừng. Trong panel có thể chọn nhiều tài khoản để Kiểm tra, Kết nối, Tạm dừng hoặc Xoá hàng loạt: tích bao nhiêu chạy bấy nhiêu trong một lượt, không cắt ở một con số cố định (4 tác vụ song song), kèm đổi tên hiển thị và gắn nhãn nhóm. Nút **Chọn theo bộ lọc** lấy toàn bộ tài khoản khớp bộ lọc trên mọi trang, không chỉ 100 dòng đang hiển thị. Nút **Check spam (@SpamBot)** mở một bản sao tạm của tệp phiên, đọc tài khoản rồi gửi đúng một tin `/start` cho **@SpamBot** và đọc câu trả lời của chính Telegram, nên phát hiện được cả trường hợp bị hạn chế gửi mà tài khoản không có cờ công khai nào. Kết quả phân loại **Sạch**, **Chờ giới hạn** (FloodWait kèm số phút còn lại), **Spam / bị giới hạn gửi** (kèm nguyên văn lý do và ngày gỡ do @SpamBot nêu), **Bị khoá**, **Đã xoá**, **Thu hồi** hoặc **Lỗi kiểm tra**. Vì mỗi tài khoản gửi một tin, bước này chạy 3 luồng và nghỉ 8 giây giữa hai lượt hỏi; tài khoản đang bị FloodWait sẽ được đánh dấu chờ và không bị hỏi liên tục. Kết quả lưu lại trong danh sách và lọc được theo nhóm Sạch / Spam / Die. Kiểm tra không tự xoá tài khoản, và không giữ kết nối sau khi xong. Xoá chỉ gỡ tài khoản và tệp phiên trên máy này; Telegram trên điện thoại vẫn đăng nhập bình thường, và đăng nhập lại sẽ thêm tài khoản trở lại. Mỗi tài khoản cần một phiên Telegram riêng. Tệp phiên tương đương mật khẩu: chỉ nhập tệp của chính bạn, không chia sẻ và không tải lên nơi khác; số phiên kết nối đồng thời phụ thuộc mạng, CPU và RAM của máy. Tài khoản đã tạm dừng không được tự kết nối lại khi mở DEXTER.

API và phiên Telegram ở thư mục %LOCALAPPDATA%\DexterLogin\telegram. Windows bảo vệ cấu hình bằng DPAPI. Tệp phiên Telethon vẫn cần giữ bí mật. Trên Ubuntu, cấu hình lưu trong ~/.local/share/DexterLogin/telegram/app.cfg với quyền 0600, không mã hóa. OTP và mật khẩu hai bước chỉ dùng để xác minh. DEXTER không gửi các giá trị này lên Worker. Tùy chọn đồng bộ tên và trạng thái ở phần giám sát hoạt động riêng.

## Proxy

Nút **Proxy** cạnh nút nhập tệp phiên mở bảng proxy. Chọn tệp `proxy.txt` (tối đa 50000 dòng) rồi **Nhập proxy**: mỗi dòng một proxy, nhận cả `socks5://user:pass@host:port`, `socks5://host:port`, `host:port:user:pass`, `host:port`, `socks4://` và `http://`; dòng trùng bị bỏ qua và dòng sai hiện kèm số dòng. Mỗi dòng có thể mở đầu bằng tên tài khoản và dấu `|`, ví dụ `acc01|socks5://user:pass@host:port`, để gắn sẵn proxy cho tệp phiên `acc01.session`. Mật khẩu được mã hoá bằng DPAPI trong `accounts.sqlite` và không bao giờ gửi lại ra màn hình. Sau khi nhập, DEXTER tự kiểm tra từng proxy (8 luồng): mở một kết nối TCP qua proxy tới máy chủ web công khai để lấy **IP thoát** và **độ trễ**, proxy chậm hơn 2,5 giây bị đánh dấu *Sống · chậm*, proxy lỗi bị gạch tên và ghi lý do. Thanh tiến trình chạy trong lúc kiểm tra và nút **Dừng kiểm tra** dừng giữa chừng. **Xuất theo lọc** trả lại đúng tệp `proxy.txt` theo đúng dạng từng dòng lúc nhập (`host:port:user:pass` vẫn là `host:port:user:pass`, URL vẫn là URL), nên nhập lại không phải sửa tay; khi mở trong trình duyệt, nút này tải tệp về thư mục tải xuống. Trước mỗi lượt đăng nhập, nhập tệp, kết nối hoặc check @SpamBot, DEXTER tự chọn một proxy **sống** chưa dùng cho tài khoản khác, mở thử tới Telegram rồi mới để phiên đăng nhập; proxy hỏng bị đánh dấu chết và thử proxy kế tiếp. Proxy sống được chia đều cho các tài khoản — nhiều tài khoản dùng chung một proxy vẫn được, không có giới hạn và không đặt mặc định. Nút **Gán cho tài khoản đang chọn** chia đều các proxy sống cho nhóm tài khoản đã chọn và giữ nguyên cách gán cho các lần sau; **Xoá tất cả proxy** gỡ cả pool lẫn cách gán. Proxy chết vẫn nằm trong danh sách kèm lý do, chỉ không được phát cho phiên mới. Nếu cả pool đều chết, DEXTER báo rõ trên trang và vẫn cho đăng nhập bằng mạng trực tiếp thay vì khoá tài khoản.

Nếu khởi động thất bại, xem %LOCALAPPDATA%\DexterLogin\khoi-dong.txt. Bản Windows chưa ký số. Tham số --background khởi động nền, chỉ hiện biểu tượng ở khay hệ thống; mở DEXTER.exe bình thường thì cửa sổ hiện ngay. Công tắc **Tự bật khi mở máy** trong cửa sổ (và **Tự khởi động cùng Windows** trong Cài đặt) dùng chung một mục khởi động của Windows, bật lên thì mỗi lần đăng nhập Windows DEXTER khởi động nền và chờ ở khay. Chạy DEXTER.exe lần nữa khi bản cũ đang chạy sẽ đưa cửa sổ đang có lên trước thay vì chạy hai backend. Cửa sổ lỗi hoặc máy thiếu WebView2 Runtime thì DEXTER mở bảng điều khiển trong trình duyệt như bản trước.

## Xây dựng và kiểm thử

Trên Ubuntu Desktop chạy `bash START-CONNECT.sh`. Trên Windows x64 dùng Python 3.12 và Node.js 22. Có thể chạy trực tiếp từ mã nguồn bằng `pythonw login/control/launcher.py` sau khi cài thư viện.

    python -m pip install -r requirements-build.txt
    python -m unittest discover -s tests -v
    python tests/check_web.py
    python tests/check_layout.py
    python tests/check_desktop.py
    node --test cloudflare/*.test.mjs
    python scripts/build_windows.py

Kết quả Windows ở dist/DEXTER.exe. Các bài kiểm thử đăng nhập dùng Telegram mô phỏng. Xem [hướng dẫn triển khai](docs/DEPLOY.md).
