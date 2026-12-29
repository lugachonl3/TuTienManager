# Tài Liệu Sao Lưu Hệ Thống — TuTienManager (Bát Hoang Lục)

> **Cập nhật lần cuối:** 2026-12-11  
> **Môi trường chuẩn:** Windows · Python `3.12.10` (`.venv\Scripts\python.exe`) · `PySide6 == 6.8.3 LTS`  
> **Game mục tiêu:** Bát Hoang Lục (`https://bathoangluc.online/*`) — cập nhật máy chủ định kỳ lúc **06:00** và **21:00** hằng ngày.

---

## 1. Kiến Trúc & Cấu Trúc Thư Mục

```text
Project Tu tien/
├── config/
│   └── accounts.json              # Cấu hình tài khoản, nhóm, trạng thái checkbox Auto, danh sách Canh Chợ
├── assets/
│   ├── wiki_items.json            # Từ điển vật phẩm (~1.528 món, gồm đồ Uyên 8900-8912)
│   └── wiki_world.json            # Từ điển bản đồ (41 map), quái, boss (65 boss), dược thảo
├── memory/
│   ├── encyclopedia/              # 65 trang Wiki & Nhật ký cập nhật đồng bộ từ bathoangluc.online
│   ├── captures/                  # Các file ghi gói tin WebSocket (WS Inspector)
│   ├── logs/                      # Nhật ký chẩn đoán hàng ngày (diag_YYYYMMDD.log)
│   ├── market_cache.json          # Cache giá chợ & danh sách đã báo
│   └── warehouse_cache.json       # Cache Kho Tổng toàn bộ tài khoản
├── docs/
│   └── BACKUP_SYSTEM_GUIDE.md     # Tài liệu sao lưu hệ thống này
└── src/
    ├── main.py                    # Cửa sổ chính, điều phối gói WS -> các module & Sidebar Tin Nhanh
    ├── packet_decoder.py          # Bộ giải mã nhị phân WebSocket (0xde bundle, zigzag varint)
    ├── boss_catalog.py            # Danh mục Boss, Map ID -> Tên Map, lịch Boss cố định
    ├── game_slot_widget.py        # Khung WebEngine từng acc, điều khiển phím nền (WASD/Shift/Space/1-6/F2)
    ├── ws_hook.py                 # Script JS inject WebSocket + chống kẹt phím WASD (Unikey/focus)
    ├── log_panel.py               # Nhật ký Log + thanh Sticker Tag cuộn ngang (không méo khung game)
    └── modules/
        ├── auto_helper.py         # Tự Đánh Boss, Farm quái, Tự nhặt vô chủ, Hồi sinh, Theo ĐT, Xả Skill
        ├── fishing_helper.py      # Tự Câu Cá ẩn nền + giải 3 Mini-game (Linh Hoàn, Thủy Tiễn, Ngư Ảnh)
        ├── boss_radar.py          # Radar Boss realtime + Tab 🎁 Lượt Boss (X/3) + Báo giờ Boss
        ├── market_scanner.py      # Quét Chợ & Sạp cá nhân (Linh Văn Đỏ 7700..7799, vật phẩm đặt trước)
        ├── herb_radar.py          # Quét Linh Dược & Thiên Niên Linh Dược (0x82)
        ├── warehouse_module.py    # Kho Tổng gộp vật phẩm mọi tài khoản
        └── ws_inspector.py        # Công cụ ghi & cắt file gói tin WebSocket
```

---

## 2. Bảng Giao Thức WebSocket Đã Giải Mã (Cốt Lõi)

Tất cả số nguyên có dấu đều mã hóa theo chuẩn **ZigZag + Varint**. Gói `RECV 0xde` là gói gộp gồm nhiều gói con `[varint(len)][payload]`.

### Gói Gửi Đi (`SEND`)
| Opcode | Chức năng | Cấu trúc / Lưu ý quan trọng |
|---|---|---|
| `0x09` | Di chuyển | `seq, x, y, dir, moving` (tọa độ pixel: `tile * 64 + 32`) |
| `0x0a` | Tấn công thường | `x, y, dx, dy, kind, skill_id` |
| `0x0b` | Đi bộ qua cổng map | Chuyển map qua cửa |
| `0x0c` | **Nhặt đồ rơi** | `0c <zigzag(drop_id)> 02` — **BẮT BUỘC đuôi `0x02`** (`0x00` bị server bỏ qua!) |
| `0x0e` | Hồi sinh | `0e 02` = hồi sinh tại chỗ; `0e 00` = về thành |
| `0x0f` | Shift Dash (Lướt) | Lướt ~192px theo hướng đang di chuyển |
| `0x11` | Truyền Tống Trận | `11 <zigzag(map_id)> 00 00` |
| `0x13` | Tương tác / Hái dược | `13 <zigzag(node_id)>` |
| `0x15` | Lệnh hệ thống | `9a 02` quăng cần · `9d 02` giật cần · `9b 02` kết thúc kéo · `81 02 01 <0/1>` bật/tắt Auto `H` · `c0 02 02 02 <ch-1>` đổi khu · `e6 06` triệu tập đội |
| `0x16` | Xã hội / Tổ đội | `0f <pid>` chuyển quyền Đội trưởng |

### Gói Nhận Về (`RECV`)
| Opcode | Chức năng | Cấu trúc / Lưu ý quan trọng |
|---|---|---|
| `0x44` | Tải map / Đồng bộ nhân vật | Chứa `my_pid`, tọa độ `(x*4, y*4)`, chuỗi nhân vật `slot\|Name\|...\|tier\|tu_vi\|hp\|mp\|stones\|map_id...` & `boss_daily_kills` |
| `0x46` | **Đồng bộ thực thể 10Hz** | Danh sách người chơi quanh mình + **toàn bộ quái sống `{eid, x, y, hp}`** tới bán kính ~3.600px |
| `0x49` | Thực thể xuất hiện | Boss (`eid 900000..909999`, `kind >= 900`), Boss Truy Nã, Quái thường |
| `0x4a` | Thực thể biến mất / chết | `eid` |
| `0x4c` | Sát thương chiến đấu | `[attacker_pid, skill_id, target_eid, x, y, dmg]` — dùng bắt cú đánh đầu tiên vào Boss (`boss_engaged`) |
| `0x4e` | **Đồ rơi ra đất** | `drop_id, item_id, qty, x, y, owner_pid, owner_lock_sec` — **`owner_pid == 0` là đồ vô chủ (nhặt ngay 0s)**; **`owner_pid == my_pid` là đồ riêng (khóa 5s đầu, bảo hộ 30s)** |
| `0x4f` | Đồ biến mất / đã nhặt | `drop_id` |
| `0x51` | Thông báo hệ thống / Thưởng | Thưởng Boss (`Hồn Điểm`, `Góp sức X%`, `Thiện duyên`, `+N <Vật phẩm>`), khóa đồ Boss, hết đan, hết linh thạch, câu cá, Chợ (`hoan_bao_dai_doi`, `auto_renew`), Bang Tranh Phong (`tranh_phong.dong`) |
| `0x58` | Danh sách Boss sống | Tọa độ ô `(x, y)` (nhân 64 sang pixel), máu, kênh |
| `0x59` | Vùng chiêu Boss (AoE / An toàn) | Vòng tròn, vành khăn, quạt, đa đợt Tuyệt Sát |
| `0x5a` | Thông báo Boss | Tuyệt Sát (`boss_ultimate`) & Boss bị hạ (`boss_killed`) |
| `0x5e` | Đồng bộ trạng thái lẻ | Tử vong/Hồi sinh (`6` phần tử có timestamp = chết), Tu Vi realtime (key `0x05`), **Cá cắn câu** (regex raw bytes: `cast_id > 0` & **`difficulty > 0`** = cá vừa cắn ở mọi hồ; `mg_type`: `1`=Linh Hoàn, `2`=Thủy Tiễn, `4`=Ngư Ảnh) |
| `0x62` | Xác nhận lệnh `0x15` | `62 9a 02 01` = phao xuống nước · `62 9e 02 01` = xong 1 chặng Mini-game |
| `0x68` | Trạng thái Tổ đội | Thành viên, map, kênh (`1..65`), máu |
| `0x73` / `0x81` | Chợ & Sạp cá nhân | Quét giá chợ & Linh Văn Đỏ (`7700 <= item_id <= 7799`) |
| `0x7b` | Sự kiện bản đồ | `0x09` = Lôi Vân Tụ Đỉnh · `0x0d` = Nguyên Khí Triều (điểm `0..120`) |
| `0x82` | Linh Dược toàn server | Vị trí & bậc (`tier >= 2` = Thiên Niên) |

---

## 3. Logic Chi Tiết Các Tính Năng Chính

### A. `⚔ Đánh Boss` (`auto_helper.py`)
- Gộp chung Né Boss & Theo Boss, liên kết công tắc tổng.
- Tối ưu Linh Văn **Thiên Lý Hành Vân** (`250px`/kích hoạt): luôn dao động/lượn vòng `145–245px` quanh Boss + chủ động Shift Dash an toàn, không đứng yên, tránh cổng map, thoát quạt đa hướng bằng Shift Dash.
- **Tin Nhanh chạm Boss:** Ngay cú đánh đầu tiên (`0x49` + `0x4c`) báo `"⚔ Đang đánh Boss <Tên>, còn X/3 lượt nhận thưởng hôm nay"` — tự reset khi đổi Map, đổi Kênh, Boss chết, và tự reset `00:00` giờ VN.
- **Tin Nhanh thưởng Boss (cửa sổ 11s):** Tổng hợp đủ 3 phần (**Trực tiếp** | **Rơi riêng** | **Đã nhặt**) vào ô Tin Nhanh của đúng nhân vật.

### B. `🌀 Farm quái` (`auto_helper.py`)
- Đọc toàn bộ quái sống 10Hz từ `RECV 0x46` (tầm quét tới `2.600px`, tự loại quái sát cổng map).
- **Ưu tiên gom pack lớn & chạy vòng quanh map:** Nếu trong tầm `400px` có `<= 2` quái mà ở xa phát hiện pack `>= 4` quái (trong cụm `280px`) → **bỏ ngay quái lẻ đang đánh dở** để lao + Shift Dash thẳng vào gom pack lớn.
- **Chạy nối quái không khựng:** Vừa chạm quái hiện tại (`<= 95px`) lập tức đánh dấu đã chạm (`2.4s`) và chuyển thẳng sang quái kế tiếp trong cùng 1 tick mà không nhả WASD, kết hợp Shift Dash (`>= 135px`, CD `2.0s`).
- **Tự hồi sinh & bảo vệ Linh Thạch:** Khi chết tự bấm `0e 02`; nếu hết linh thạch (`0x51` hoặc vẫn chết sau 2 lần thử) → chỉ tự tắt `🌀 Farm quái`, giữ nguyên auto `H` của game.
- **Giữ nguyên sau Disconnect:** Khi server ngắt kết nối và tự tải lại, xóa sạch trạng thái chết/mục tiêu cũ và tự bật lại `H` để `🌀 Farm quái` tiếp tục ngay.

### C. `💰 Tự nhặt` (`auto_helper.py`)
- **CHỈ nhặt đồ vô chủ (`owner_pid == 0`, hoặc đồ người khác hết hạn bảo hộ 30s) ngay lập tức (0s chờ)** bằng gói `SEND 0c <did> 02`, tầm tự chạy tới `LOOT_WALK_RANGE = 580px`.
- Bỏ qua hoàn toàn đồ riêng của nhân vật (`owner_pid == my_pid`) để không dính khóa 5s và để auto game tự gom.

### D. `🎣 Tự Câu Cá` (`fishing_helper.py`)
- Phát hiện cá cắn 100% từ `RECV 0x5e` (`cast_id > 0` và `difficulty > 0`, hỗ trợ chuỗi >127 byte & mọi bậc hồ).
- Kéo thanh xanh lá với dự đoán quán tính theo `difficulty`.
- Tự giải cả 3 Mini-game giao diện modal tối mới:
  - **Linh Hoàn:** Connected-component vành xám xanh + mặt trong tối + cung vàng kim + kim trắng tinh.
  - **Thủy Tiễn:** Click trực tiếp nút mũi tên trên D-pad ảo theo thứ tự dãy.
  - **Ngư Ảnh:** Tách mặt ao & bấm trúng 3 bóng cá.

### E. Quy Tắc Vận Hành Cố Định
- **Không** đưa *Khe Nứt Thượng Giới* vào Boss Radar.
- **Không** xử lý *Truyền Thừa Bia (Ngộ Đạo Bia)* (đã gỡ bỏ hoàn toàn).
- Giữ chuẩn `PySide6 == 6.8.3 LTS` và giới hạn kênh `1..65` (gồm Khu Ưu Tiên `51..60`).
- **Lịch Boss cố định:** Boss Thế Giới giờ lẻ (`01..23`, trừ `05:00` & `21:00`), Boss Bản Đồ giờ chẵn (`00..22`, trừ `06:00`), Huyết Anh `12:30/19:45`, Thanh Tiêu `12:30/18:00`, Chu Mẫu `14:00/17:00/21:30` (T2–T6) · `14:00/16:30/17:30` (T7–CN), Huyền Quy `11:40/15:40`, Phệ Mạch `22:10`.
