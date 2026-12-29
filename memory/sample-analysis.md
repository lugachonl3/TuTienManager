# Phân tích Kiến trúc Tham khảo: `Sample.exe`

## 1. Thông tin siêu dữ liệu (Metadata)
- **Tên file:** `Sample.exe` (`124.58 MB`)
- **ProductName:** `VoLamLuoi`
- **FileVersion:** `11.20.0`
- **FileDescription:** `VOLAMIDLE Manager - 4 nhóm tab, mỗi nhóm tối đa 4 tài khoản; quản lý phiên và Log nhân vật`
- **Tác giả/Nguồn:** Cộng đồng VOLAMIDLE - Admin NOV

## 2. Công nghệ & Kiến trúc nhận diện được
- **Ngôn ngữ & Đóng gói:** Python đóng gói dạng one-file bằng **PyInstaller** (có marker `MEI`, `PYZ`) kèm nén **UPX**.
- **Giao diện & Trình duyệt nhúng:** **Qt (PySide6 / PyQt6)** kết hợp nhân trình duyệt nhúng (**QtWebEngine / Chromium**).
- **Cơ chế cô lập tài khoản (Multi-account):**
  - Trong `QtWebEngine`, mỗi tài khoản được cấp một `QWebEngineProfile` riêng biệt với `PersistentStoragePath`, `CachePath`, `CookieStore` và (tùy chọn) `HttpUserAgent` độc lập -> web game nhận diện mỗi ô tài khoản như một trình duyệt / máy tính riêng.

## 3. Điểm hay có thể học hỏi cho `TuTienManager`
1. **Bố cục quản lý theo nhóm:** Chia thành nhiều nhóm tab (ví dụ 4 nhóm × 4 tài khoản = 16 acc), dễ quan sát song song dạng lưới hoặc chuyển nhanh giữa các nhóm.
2. **Quản lý phiên (Profile Manager):** Lưu sẵn phiên đăng nhập từng tài khoản theo thư mục riêng, mở lại không cần đăng nhập lại từ đầu.
3. **Bảng Log nhân vật tập trung:** Thu thập sự kiện/trạng thái từ các acc về một khung log chung để dễ giám sát khi treo auto.

## 4. Điểm cần lưu ý / cải thiện so với `Sample.exe`
- Đóng gói PyInstaller + QtWebEngine khá nặng (~125 MB) và khởi động hơi chậm do giải nén tạm.
- Nếu cần nhẹ hơn trên Windows, có thể cân nhắc **C# (.NET) + WebView2** (chỉ vài MB, dùng sẵn runtime Edge trên Windows); còn nếu ưu tiên tốc độ phát triển & hệ sinh thái cào/xử lý dữ liệu Python thì **Python + PySide6 (QtWebEngine)** là lựa chọn sát nhất với `Sample.exe`.
