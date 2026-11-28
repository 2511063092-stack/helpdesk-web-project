# Hệ thống Tiếp nhận và Xử lý Yêu cầu Hỗ trợ Kỹ thuật (IT Helpdesk)

Ứng dụng web quản lý tập trung quy trình tiếp nhận, phân công, theo dõi xử lý sự cố CNTT nội bộ cho doanh nghiệp, xây dựng bằng **Python / Django**, **SQLite** và **Bootstrap 5**.

## 1. Tính năng cốt lõi
- **Quy trình xử lý khép kín theo 5 trạng thái:** `Mới tạo → Đã phân công → Đang xử lý → Đã giải quyết → Đã đóng` (hỗ trợ người gửi **Yêu cầu xử lý lại kèm lý do** quay về `Đang xử lý`, khóa cứng phiếu `Đã đóng`).
- **Phân quyền 3 vai trò (RBAC) ở cả giao diện và Backend:**
  - **Nhân viên (`EMPLOYEE`):** Gửi yêu cầu (tự động sinh mã `HD-xxx`), theo dõi phiếu của mình, xác nhận đóng hoặc yêu cầu xử lý lại khi phiếu `Đã giải quyết`.
  - **Kỹ thuật viên (`TECH`):** Xem và cập nhật tiến độ, kết quả xử lý cho các phiếu được giao.
  - **Quản lý (`MANAGER` / Superuser):** Xem toàn bộ yêu cầu, phân công kỹ thuật viên đang hoạt động, đặt hạn xử lý và truy cập trang Thống kê.
- **Toàn vẹn dữ liệu & Truy vết:** Bọc giao dịch bằng `transaction.atomic()`, tự động ghi `TicketHistory` và gửi thông báo trong ứng dụng (`Notification`) kèm bộ đếm chưa đọc trên thanh điều hướng.
- **Tìm kiếm, Lọc & Dashboard:** Tìm theo mã/tiêu đề, lọc trạng thái/danh mục; trang Dashboard thống kê đủ 5 trạng thái riêng lẻ, lọc theo khoảng thời gian, thống kê theo danh mục/kỹ thuật viên và cảnh báo phiếu quá hạn.
- **Bảo mật & Vận hành:** Tách khóa bí mật qua `.env` (kèm `.env.example`), ghi nhật ký lỗi hệ thống vào `logs/error.log`.

## 2. Hướng dẫn cài đặt và chạy demo (Windows PowerShell)

```powershell
# 1. Tạo và kích hoạt môi trường ảo
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. Cài đặt thư viện phụ thuộc
pip install -r requirements.txt

# 3. Tạo file cấu hình môi trường từ file mẫu
Copy-Item .env.example .env

# 4. Khởi tạo cơ sở dữ liệu
python manage.py migrate

# 5. Khởi tạo dữ liệu mẫu chuẩn (5 tài khoản + 10 phiếu mẫu 3-2-2-2-1)
python manage.py seed_demo --reset

# 6. Chạy máy chủ cục bộ
python manage.py runserver