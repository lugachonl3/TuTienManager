# Thiết kế Kiến trúc & Giao diện: `TuTienManager` (v1.1 — Khung mở rộng)

## 1. Kiến trúc Mở rộng (Plugin / Module Architecture)
Để thêm từng tính năng tự động hóa mới về sau **mà không phải sửa hay xây lại bộ khung chính**:
- **`src/app_context.py` (`AppContext`):** Cầu nối trung tâm cung cấp API chuẩn cho mọi module (truy cập các ô game đang mở, gọi `slot.run_js(...)`, đọc/ghi cấu hình riêng theo `module_id` trong `accounts.json`, ghi log tập trung, lắng nghe sự kiện đổi trạng thái ô/nhóm).
- **`src/modules/base_module.py` (`BaseModule`):** Lớp nền chuẩn mọi tính năng kế thừa (`module_id`, `title`, `on_attach()`, `on_shutdown()`).
- **`src/modules/__init__.py` (`REGISTERED_MODULES`):** Chỉ cần tạo file mới trong `src/modules/` và đăng ký 1 dòng vào danh sách -> tự hiển thị thành tab mới ở khu vực **Công cụ game** trên Sidebar trái.

## 2. Bố cục Giao diện (v1.1)
- **Sidebar bên trái (thu gọn/mở rộng được):**
  - Nút thao tác nhanh nhóm (`▶ Mở ô hiện`, `⏹ Tắt nhóm`, `⟳ Tải lại`).
  - Chọn nhanh 4 Nhóm (`N1..N4`) kèm số tài khoản đang chạy.
  - Danh sách 8 tài khoản với **chấm màu trạng thái** (`xanh` ổn / `vàng` tải / `xám` chờ / `đỏ` lỗi), bấm tên để nhảy thẳng sang acc đó, nút `Bật/Tắt` nhanh.
  - Khung **Module mở rộng** (`QTabWidget`) ở nửa dưới.
- **Khu vực bên phải:**
  - **Thanh trên:** `Xem 1 / Xem 4 / Xem 8`, chọn trang `1–4 / 5–8`, mức RAM (`low / lowest / normal`), `Mute nhóm`, **CPU/RAM realtime**, nút ẩn/hiện Log.
  - **Dãy nút chọn nhanh tài khoản (`Quick Account Bar`):** Hiện đủ tên 8 tài khoản kèm viền màu trạng thái — bấm 1 click chuyển thẳng sang xem `1x1` nhân vật đó.
  - **Lưới game:** Mỗi ô có Lazy Load, nút Zoom (`- / 100% / +`), `Mở/Đóng`, `Reload`, `Mute`, `Phóng to`, `Đổi tên`, và `QuietWebEnginePage` lọc bớt cảnh báo WebGL vô hại.
  - **Bảng Log tập trung** ở cạnh dưới (thu gọn được).
