# Ghi chú Giao thức WebSocket (Chỉ đọc) — Bát Hoang Lục

*(Tổng hợp từ kiểm chứng thực tế trên `wss://bathoangluc.online/ws`)*

## 1. Đồng bộ Nhân vật (`RECV 0xde`, chuỗi phân cách `|`)
- Mẫu: `1|One Hit|-1|1|1|3530|165|60|1261|17|...`
  - `[1]`: Tên nhân vật
  - `[3]`: Bậc/Cảnh giới (`1..36+`)
  - `[5]`: Tu vi
  - `[6]`: HP hiện tại
  - `[7]`: MP hiện tại
  - `[8]`: Linh thạch
  - `[9]`: Map ID (`0`=Thanh Khê Thôn, `1`=Kinh Cức Lâm, `5`=Kim Sa Hạp Cốc, `6`=Cửu U Chiểu, `17`=Long Uyên Phong)

## 2. Số Khu hiện tại (`RECV 0xde`)
- Đoạn mẫu: `28 3c 00 00 00 00 ... 00 00 01 <ASCII digits>` -> số Khu đang đứng (`"1"`, `"20"`, `"21"`...).

## 3. Bật / Tắt Tự đánh (`SEND 0x15`)
- `15 81 02 01 02` (Bật) / `15 81 02 01 00` (Tắt).

## 4. Bảng Chọn 50 Khu (`RECV 0xde` chứa sub-packet `0xaa`)
- Trigger khi mở bảng chọn Khu / truyền tống tới bản đồ (`SEND 15 c1 02 01 <map_id*2>`).
- Cấu trúc trong `0xaa`:
  - `aa <map_id*2> ... 01 32 <count>` theo sau bởi `<count>` record 5 byte:
  - `[khu_idx*2, val1, val2, party_count*2, flag]`
  - `khu = (byte0 >> 1) + 1`
  - `party_count = byte3 >> 1` (số đồng đội trong khu)
  - **`(flag & 0x04) != 0`**: **💀 Đang CÓ BOSS sống** (vd `0x06`, `0x0e`)
  - **`(flag & 0x08) != 0`**: **🔥 Đang CÓ EVENT** (vd `0x0a`, `0x0e`)

## 5. Spawn Boss trong map đang đứng (`RECV 0xde` chứa `0x49`)
- Entity Boss có tên tiếng Việt rõ ràng + máu tối đa lớn (`3–4 byte varint`) + cờ Boss riêng (`0x49`).

## 6. Tin Chat Hệ thống / Thông báo (`RECV 0x5d`)
- Dùng mã key dịch thuật `game.notices.<key>` + tham số tách bởi `\x01` / `\x03`.

## 7. Thông báo Nhặt đồ / Nhận vật phẩm (`RECV 0x51`)
- Gửi thẳng dạng `<color=#HEX>+N Tên Vật Phẩm</color>` (ví dụ: `<color=#E08CFF>+1 Bách Binh Giới</color>` = Tím, `<color=#E8C547>+1 Kim Hoàn Xà Đảm</color>` = Vàng/Truyền Kỳ).
- Phân loại phẩm chất chính xác 100% theo mã màu `#HEX` + tên vật phẩm.

## 8. Đóng gói Batch (`RECV 0xde`) & Danh sách Boss Toàn Thế Giới (`sub=0x58`)
- `0xde` chứa nhiều gói con nối tiếp: `[zigzag_varint(sub_len)] [sub_opcode] [payload]`.
- **`sub=0x58` (World Boss Live List — server tự đẩy mỗi 1–4s, KHÔNG cần mở `M`):**
  - `buf[1] = count` (số lượng Boss đang sống trên toàn thế giới).
  - Mỗi Boss gồm: `boss_id`, `map_id`, `x`, `y`, `f5`, `hp`, `max_hp`, `st1`, `st2` (đang bị đánh), `5B pad`, `expire_ts` (Unix timestamp), `8B pad` — tất cả số nguyên dùng ZigZag Varint.
  - Đã xác minh khớp `107/107` byte: `boss_id=986, map_id=6` (*Cửu U Chiểu — Hộ Dược Yêu Vương*), `boss_id=947, map_id=17` (*Long Uyên Phong — Long Uyên Hắc Long*, máu tụt realtime `30.5% -> 30.2%`).
