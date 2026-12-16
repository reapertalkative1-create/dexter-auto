# DEXTER CONNECT — Windows x64
Giải nén toàn bộ ZIP vào một thư mục. Nhấn đúp DEXTER-CONNECT.exe.
Không cần cài Python, không cần CMD. Giao diện giữ nguyên hai nút Sao chép mã và Tạo mã mới.
Website cố định: https://dexter-auto.finnhr.workers.dev/

Nếu máy đã được cấp quyền, EXE tự tạo mã khi mở. Nếu chưa được cấp quyền, chạy DEXTER-SETUP.exe một lần và nhập BACKEND_ENROLL_TOKEN từ Worker. Thông tin được mã hóa bằng Windows DPAPI theo tài khoản hiện tại. Không có secret nào nằm trong EXE hoặc GitHub. Không bỏ xác thực của Worker hiện tại.

Giữ backend DEXTER gốc chạy riêng trên máy. EXE này chỉ ghép nối và giám sát TCP, CPU/RAM, không chứa backend nghiệp vụ Telegram. Ubuntu vẫn dùng agent Python.

Mã nguồn: https://github.com/reapertalkative1-create/dexter-auto
Build thủ công trên Windows x64: python -m pip install -r requirements-build.txt; python scripts/build_windows.py
EXE chưa được ký Authenticode; Windows SmartScreen có thể cảnh báo. Kiểm tra SHA256.txt và nguồn tải trước khi chạy.
