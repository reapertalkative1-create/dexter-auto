# DEXTER khi chạy liên tục

Giảm CPU, RAM và tài nguyên bỏ sót khi nhiều phiên hoạt động hàng ngày. Tải
kiểm tra: 202 tài khoản giả, một cụm gồm 142 phiên × 131 nhóm, có chờ
nguồn, FloodWait và các lần dừng nhanh. Số đo khi tạm dừng không đủ để
kết luận nguyên nhân của báo cáo 10 GB sau nửa giờ.

## Cách làm

Giảm lượng công việc ở từng lần làm mới và khi phiên nhàn rỗi. Làm mới
thưa hơn đơn thuần vẫn phải dựng toàn bộ danh sách. Ngắt kết nối giữa
các lần gửi sẽ buộc mỗi tài khoản mở lại kết nối và xác thực nhiều lần.
Giữ kết nối và cơ chế kiểm tra kết nối hiện tại. Chỉ cần nhận sự kiện
Telegram lúc đăng nhập; các thao tác còn lại dùng phản hồi trực tiếp.
Kiểm tra bằng Telethon 1.42.0 ngoại tuyến, kể cả khi hết hạn đồng bộ.

Lấy thời gian còn lại từ đồng hồ đơn điệu khi đọc trạng thái. Dừng huỷ
tác vụ đang ngủ ngay, vẫn giữ tiến độ. Tác vụ cũ không được đóng hay ghi
đè phiên mới. Khi thoát, chờ thu hồi kết nối và tệp tạm do lần chạy sở
hữu trước khi đóng SQLite. Không dọn tệp lạ trong thư mục tạm của máy.

Cho bảng điều khiển yêu cầu trạng thái gọn: ngoài tab Chuyển tiếp bỏ qua
hàng chờ; trên tab lấy số tổng hợp; chỉ đọc nhóm của phiên đang xem hoặc
phiên đầu khi sửa. Giữ hợp đồng đầy đủ cho ứng dụng gọi API cũ. Chỉ làm
mới định kỳ khi cửa sổ hiện; tải ngay khi hiện lại. Giữ hai bảng, bộ lọc,
vị trí cuộn, lựa chọn nhiều trang, tiếng Việt và nội dung bản nháp.

## Điều kiện nghiệm thu

Từng phiên vẫn có hàng chờ, vòng, thời gian chờ và lỗi riêng; quyền sở hữu
tài khoản duy nhất. Giữ nguyên chuyển tiếp bài gốc, quy tắc vào nhóm,
chờ nguồn 150–180 giây, chờ đủ FloodWait và thao tác Bắt đầu từ vòng mới.
Đo cùng tải trước/sau qua mốc 30 phút, kiểm tra số tác vụ, bộ nhớ riêng,
CPU và lượng dữ liệu trả về. Thử nghiệm chỉ dùng hồ sơ tạm, không thực
hiện thao tác Telegram thật. Không suy diễn thời gian chạy nhiều tháng
từ phép thử ngắn. Kiểm thử cục bộ và CI, đối chiếu tệp phát hành, sao lưu
và chỉ thay bản đang dùng khi không có công việc đang chạy.
