# Chi tiết cụm chuyển tiếp

**Mục tiêu:** Theo dõi nhiều tài khoản và xem nhóm của tài khoản đang chọn trong cùng cửa sổ. Giữ nguyên dữ liệu, API, quyền điều khiển và cách tính thời gian.

**Phương án:** Chọn A, hai bảng cạnh nhau để xem đồng thời. B tách hai thẻ sẽ phải chuyển qua lại. Trên cửa sổ hẹp, xếp hai bảng theo chiều dọc, cho từng bảng cuộn riêng.

**Hiển thị:** Cửa sổ chiếm gần hết vùng làm việc. Đầu cửa sổ ghi số cụm, số tài khoản, tổng lượt gửi và bỏ qua. Đưa liên kết nguồn ra khỏi dòng thống kê, vẫn xem được khi cần. Các nút trạng thái có số lượng và lọc được, kết hợp tìm theo số tài khoản.

**Thao tác:** Mỗi dòng có số tài khoản, trạng thái, tiến độ, một đồng hồ và nút Dừng hoặc Bắt đầu. Chọn tài khoản để xem thông báo đầy đủ, nhóm và bộ lọc nhóm. Không lặp thông báo ở từng hàng. Phân biệt chờ với lỗi. Giữ Sửa cụm, Dừng cả cụm và một nút đóng. Giữ bộ lọc, tài khoản được chọn và vị trí cuộn khi cập nhật. Lọc không tác động tới việc gửi.
