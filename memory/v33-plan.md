# Kế hoạch Nâng cấp TuTienManager v3.3 (Chờ duyệt triển khai)

## 1. Tự Tạo / Bù Tổ Đội + Đánh dấu & Chuyển Đội trưởng
- **Giao thức đã giải mã (`ws_capture_20261204_153922.json`):**
  - Mời tổ đội: `SEND 16 0b <zigzag_varint(target_pid)> 00 00` (7 byte). Không cần gói tạo đội riêng.
  - Cooldown máy chủ: **3.0 giây / lời mời** (`RECV 0x51`: `"Gửi lời mời chậm thôi, đạo hữu."`). Nhịp an toàn: `3.5 – 4.2 giây`.
  - Đồng ý vào đội: `SEND 16 0c <zigzag_varint(leader_pid)> 02 00`.
  - Chuyển Đội trưởng: `SEND 16 0f <zigzag_varint(target_pid)> 00 00` (7 byte, đã giải mã từ `ws_capture_20261204_165429.json` — cả 2 cách nameplate & giao diện tổ đội đều gửi cùng 1 gói này).
  - Trạng thái đội & Đội trưởng thực tế: `RECV 0x68` (`leader_pid`, tối đa 5 thành viên).
- **Giao diện (tích hợp trong `🤖 Auto` + 1 nút nhanh Top Toolbar):**
  - Đánh dấu **`👑`** trực tiếp bên cạnh nhân vật đang thực sự giữ quyền Đội trưởng theo `RECV 0x68`.
  - Cột chọn thành viên `👥 Đội` (tối đa 4 thành viên + 1 Đội trưởng = 5 người, lưu cấu hình).
  - Thanh thao tác gọn: **`🤝 Tạo / Bù Đội (X/5)`** + **`👑 Chuyển ĐT`** + checkbox **`🔄 Tự bù`** (15s kiểm tra 1 lần, tối đa 3 lần/acc/5 phút).
  - Thành viên trong đội hình tự động chấp nhận lời mời từ đúng `leader_pid` khi đang chạy Tạo/Bù đội.

## 2. Tự Né Chiêu Tuyệt Sát Boss + Tự Đi Theo Boss + Vá & Nâng cấp Nhặt Đồ Vô Chủ
- **Giao thức Tuyệt Sát Boss đã giải mã (`ws_capture_20261204_160507.json` & `160537.json`):**
  - Báo hiệu (`RECV 0x5a`): `game.boss_ultimates.start_ultimate.thi_trien_tuyet_sat.<Tên Boss>.<Tên Chiêu>.Vào vòng sáng trước khi rìu bổ xuống!`
  - Vùng hiệu ứng (`RECV 0x59`, tới sau ~114ms): mảng các vùng kèm thời gian đếm ngược `float32` (`4.95s`):
    - `flag_safe == 1`: Vùng tuyệt sát khổng lồ (`r = 640.0` quanh Boss).
    - `flag_safe == 2`: Các **Vòng Sáng An Toàn** (`r = 42.0`, tọa độ `(x, y)` chính xác từng pixel).
    - `flag_safe == 0`: Chiêu AoE thường của Boss.
  - Cần bổ sung `0x5a` và `0x59` (chỉ qua khi `len > 2`) vào `KEEP_RECV` của `ws_hook.py`.
- **Tự Né Chiêu Tuyệt Sát:**
  - Khi phát hiện `0x59` có `flag_safe == 2`, chọn vòng sáng gần nhân vật nhất -> điều khiển WASD chạy thẳng vào tâm vòng (`<= 25` đơn vị thì dừng yên chờ hết `dur` giây), sau đó tự phục hồi đánh Boss.
- **Tự Đi Theo Boss:**
  - Bám tọa độ Boss theo `RECV 0x58` (~2 lần/giây, siêu nhẹ, không cần giải mã 4.000 gói `0x4b`), chạy vào tầm đánh (`~180–240` đơn vị), tự dừng khi nhận `0x5a` (`boss_killed`).
- **Khóa loại trừ & Thứ tự ưu tiên hành động (không chồng chéo WASD):**
  - Nếu ô đang bật **`🏃 Theo ĐT`** (và công tắc tổng `Theo ĐT` đang BẬT): **KHÔNG kích hoạt** `Tự né tuyệt sát`, `Tự đi theo Boss` và không tự chạy đi nhặt đồ — chỉ nhặt đồ Boss nằm sẵn trong tầm.
  - Nếu ô KHÔNG bật `Theo ĐT`: ưu tiên cứng **1. Tự né Tuyệt Sát (`0x59` `flag_safe=2`) → 2. Tự chạy nhặt đồ Vô Chủ (`0x4e`) → 3. Tự đi theo Boss (`0x58`)**.
  - Di chuyển bằng **phím nền `W/A/S/D`** (theo tọa độ thế giới, không bị ảnh hưởng bởi zoom/UI/chế độ lưới như click chuột).
- **Đánh giá & Nâng cấp `💰 Tự nhặt đồ Vô Chủ` (`0x4e`):**
  - **Vá lỗi chí mạng:** `_parse_loot_drop_0x4e` hiện đang đọc lệch 1 byte trên **Trang bị Boss có chuỗi metadata** (`B174/11/8/...`), khiến 100% trang bị Kim Đan vô chủ rơi từ Boss bị bỏ sót!
  - Đọc trực tiếp `owner_lock_sec` (float32 ở đuôi `0x4e`: `0s` cho đồ vô chủ, `30s` cho đồ có chủ) + thêm timer 1s để tự nhặt ngay khi hết 30s khóa chủ dù nhân vật đứng yên.
  - (Tùy chọn) Tự chạy tới nhặt đồ vô chủ rơi cách 3.6–6 ô khi Boss vừa chết (chỉ khi không bật `Theo ĐT`).

## 3. Bảng Xem Nhanh Vị Trí & Delay (`5s quái` / `10s PK`) cạnh Log góc dưới phải
- **Bố cục:** Chia thanh dưới bằng `QSplitter` ngang: **Trái (~55%) = Log** | **Phải (~45%) = Bảng Trạng Thái Nhanh**.
- **Các cột hiển thị (tối đa 8 dòng theo nhóm hiện tại, bấm vào dòng để nhảy nhanh tới tab đó):**
  - `Tên` (kèm `👑` nếu là Đội trưởng) | `Map` | `Khu` | `Delay` (`⚔ 4.2s` cam khi đang khóa 5s giao chiến | `🩸 8.5s` đỏ khi khóa 10s PK | `🟢 Sẵn sàng`).
- **Nguồn tính Delay:** Kết hợp phản hồi `0x51` (`thoát chiến 5 giây`, `10 giây PK`) + bắt mốc giao chiến chủ động (`0x4d` sát thương / `0x0a` đánh) để đếm ngược realtime.
