# TuTienManager — Ghi chú Kỹ thuật & Quy tắc Phòng ngừa Lỗi Tái phát

> **Bắt buộc đọc & kiểm tra trước mỗi lần chỉnh sửa `src/modules/auto_helper.py` hoặc `src/packet_decoder.py`.**

## 1. Schema chuẩn của `CharacterState` (`src/packet_decoder.py`)
`CharacterState` **KHÔNG CÓ** các thuộc tính `.x`, `.y`, `.hp_max`, `.mp_max`!
Các thuộc tính hợp lệ duy nhất của `CharacterState`:
- `name`, `tier`, `realm`, `tu_vi`, `hp`, `mp`, `spirit_stones`
- `map_id`, `map_name`, `channel`, `auto_combat`
- `inventory`, `specialty_inventory`, `specialty_tabs`, `specialty_cf_map`, `bag_used`
- `daily_quests`, `ruins_left`, `thien_duyen`, `boss_daily_kills`, `boss_daily_kills_day`, `last_updated`

### Cách lấy đúng:
- **Tọa độ nhân vật `(x, y)`:** LUÔN lấy từ `self._slot_pos.get(slot_key)` (trả về `(x, y, moving)` hoặc `None`). Nếu `pos is None` thì bỏ qua / dùng `0.0`, **TUYỆT ĐỐI KHÔNG** fallback sang `ch.x` hay `ch.y`!
- **Máu tối đa (Max HP):** LUÔN lấy từ `self._slot_max_hp.get(slot_key, 0)` (cập nhật theo đỉnh `ch.hp`), **TUYỆT ĐỐI KHÔNG** truy cập `ch.hp_max`!

## 2. Quy tắc Đồng bộ Unity Client (Bát Hoang Lục WebGL)
- **Tắt/bật `Tự đánh (Săn quái)` thật sự:** KHÔNG gửi thô `SEND 15 81 02 01 00` qua WebSocket (Unity cục bộ không biết và vẫn tiếp tục chạy đuổi quái!). Phải gửi phím tắt nền `` ` `` (`slot.tap_auto_combat_bg()`).
- **Click chuột nền (Ground Click):** Chỉ dùng `slot.click_ground_offset_bg()` với hộp tâm an toàn `[0.34..0.66] × [0.30..0.68]` ở cửa sổ chính (`>= 720×420`), KHÔNG click ở cửa sổ Mini.

## 3. Quy tắc Kiểm thử Bắt buộc sau mỗi lần sửa code
1. Biên dịch sạch toàn bộ `src/**/*.py`.
2. Chạy kiểm tra AST quét mọi truy cập thuộc tính trên biến `ch*` (đảm bảo 0 thuộc tính ngoài `CharacterState.__dataclass_fields__`).
3. Khởi chạy thực tế `TuTienManagerWindow()` và chạy thử nhánh code mới với dữ liệu giả lập (bao gồm trường hợp `pos is None`!).

## 4. Quy tắc Bắt buộc — Bộ Lõi Lệch Pha Tự Nhiên (`Centralized Desync Engine`, từ v7.30)
Mọi tính năng auto hoạt động trong map thêm mới sau này trong `src/modules/auto_helper.py` **BẮT BUỘC** đi qua 4 hàm lõi dùng chung (tự nhận mức `desync_level`: `off` / `light` / `medium` / `strong` và chỉ kích hoạt khi có `>= 2` acc cùng map):
- **Tản vị trí đứng:** `ox, oy = self._desync_offset(slot_key, map_id, scope, max_r=...)`
- **Độ trễ phản xạ mục tiêu mới:** `if not self._desync_reaction_ready(slot_key, map_id, target_sig): continue`
- **Nhịp Dash lệch pha:** `self._desync_dash_ready(slot_key, map_id, base_cd)` + `self._desync_mark_dashed(...)`
- **Chia mục tiêu không đụng hàng:** `self._desync_claim_target(slot_key, map_id, scope, candidates, key_fn)`
- **Ngoại lệ 0ms (KHÔNG áp dụng delay):** Né Tuyệt Sát / AoE Boss (`dodge_boss`) và bắn `⚡ Khai Khẩu` Turbo `35ms`.
