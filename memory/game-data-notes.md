# Ghi chú Khảo sát Game Bát Hoang Lục (`bathoangluc.online`)

## 1. Kiến trúc Frontend & Giao tiếp
- **URL chơi game:** `https://bathoangluc.online/play/?server=wss://bathoangluc.online/ws`
- **Engine:** **Unity WebGL** (`<canvas id="unity-canvas">`, tải `Build/<hash>/Web.data`, `Web.framework.js`, `Web.wasm`, `StreamingAssets`).
- **Giao tiếp Server:** **WebSocket** trực tiếp (`wss://bathoangluc.online/ws`).
- **Hàm ý kỹ thuật quan trọng:**
  - Giao diện game render hoàn toàn trên **Canvas WebGL (WASM)**, **không phải HTML DOM** như các game web chữ/HTML thông thường.
  - Không thể tương tác bằng CSS/DOM selector (như `querySelector().click()`).
  - Bộ nhớ WASM khởi điểm từ **256 MB trở lên** mỗi phiên (chưa tính VRAM/GPU cho WebGL context).

## 2. Các tham số tối ưu có sẵn trên trang `/play/`
- `?mem=normal|low|lowest`: Chế độ giảm bộ nhớ có sẵn của game (`low`/`lowest` giảm cache, tắt một số hiệu ứng nặng).
- `localStorage["ef_screen"]`: Lưu tùy chọn hướng màn hình (`0`: Tự động, `1`: Ngang, `2`: Dọc).
- `localStorage["ef_lang"]`: Ngôn ngữ giao diện.
- Cache dữ liệu Unity: Dùng `Cache Storage` (`UnityCache_<company>_<product>`) và `IndexedDB` (`UnityCache`).

## 3. Cơ chế nhận diện thiết bị & Chống Clone (Phát hiện trong HTML công khai)
Trang `/play/` triển khai hệ thống kiểm tra thiết bị (`device-id`, cập nhật 26/11):
1. **`GET /api/device`**: Đồng bộ mã thiết bị giữa `localStorage["ef.did"]` và HttpOnly cookie `ef_did`.
2. **`POST /api/device/pow`**: Yêu cầu Proof-of-Work (SHA-256) trước khi vào game.
3. **`POST /api/device/fp`**: Gửi chữ ký đặc trưng thiết bị (device fingerprint, dạng SHA-256, server lưu salted HMAC 30 ngày).

> **Hệ quả rủi ro:** Việc chỉ tách thư mục Profile/Cookie/LocalStorage sẽ **không đảm bảo** game xem 2 phiên trên cùng 1 máy là 2 PC khác nhau, vì server còn đối chiếu thêm fingerprint thiết bị và PoW.
