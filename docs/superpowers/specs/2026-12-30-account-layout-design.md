# Bố cục thống kê tài khoản

Mục tiêu: giúp người dùng đọc nhanh trạng thái của cùng một danh sách tài khoản, tránh lặp thông tin và dành thêm chỗ cho danh sách.

## Phương án

- A: ẩn trạng thái có số lượng bằng 0. Gọn hơn nhưng vị trí các bộ lọc thay đổi theo dữ liệu.
- B (người dùng chọn): giữ đủ bộ lọc theo thứ tự cố định, tách kết nối và kết quả kiểm tra. Khi thiếu chiều rộng, từng nhóm tự xuống dòng.

## Thiết kế đề xuất

- Kết nối: Tất cả và 5 bộ lọc kết nối. Kiểm tra: 12 kết quả. Mỗi nút chỉ hiện tên và số lượng trên một dòng. Làm mờ số 0, giữ rõ bộ lọc đang chọn.
- Bỏ dòng tổng hợp sạch/spam/die và các chú thích lặp. Giữ phân trang ở cuối danh sách.
- Dùng số đã chọn trên thanh thao tác, giữ khả năng bỏ chọn tất cả tại đó. Đặt tổng số nhãn ở bộ lọc nhãn.
- Giữ thao tác bấm để lọc, bấm lại để bỏ lọc và đồng bộ với danh sách trạng thái. Kiểm tra ở cả màn hình rộng và hẹp, với dữ liệu tạm.
- Phạm vi: giao diện quản lý tài khoản và kiểm thử. Giữ nguyên cách đếm, dữ liệu, máy chủ và chuyển tiếp.
