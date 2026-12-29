# Môi trường & Công cụ Dự án (`TuTienManager`)

## 1. Công nghệ đã chốt (Tham khảo `Sample.exe`)
- **Ngôn ngữ:** Python 64-bit
- **UI & Trình duyệt nhúng:** `PySide6` (`QtWebEngineWidgets` / `QWebEngineProfile`)
- **Đóng gói (giai đoạn cuối):** `PyInstaller` (tùy chọn nén `UPX`)

## 2. Hiện trạng môi trường trên máy (Kiểm tra ngày 2026-12-02)
- **Python hiện có:** `Python 3.15.2` (`C:\Python315\`) — `pip 26.2.2`
- **PySide6 / QtWebEngine:** Chưa cài đặt, nhưng đã kiểm tra `--dry-run`: **`PySide6 6.12.1` + `PySide6_WebEngine 6.12.1.140`** dùng wheel `cp310-abi3-win_amd64`, **tương thích trực tiếp với Python 3.15.2** (không cần cài thêm bản Python cũ).
- **Các gói đã cài trong `.venv`:** `PySide6 6.12.1` (kèm `PySide6_WebEngine 6.12.1.140`), `psutil 7.2.2`.
