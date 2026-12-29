# 📋 KẾ HOẠCH NÂNG CẤP TỔNG THỂ — `TuTienManager v3.9`

> **Ngày lập:** `2026-12-06 12:40 (+07:00)`
> **Phiên bản nền:** `v3.8` (`Python 3.12.10` + `PySide6 6.8.3 LTS`)
> **Nguồn phân tích:** Chuỗi capture thật `G1S1` (`120135_p01..121114`), `G1S2` (`115346`), 5 ảnh giao diện câu cá mới, và khảo sát toàn bộ codebase `src/`.

---

## TỔNG HỢP 11 HẠNG MỤC & CHẨN ĐOÁN GỐC

### 1. 🩺 Diagnostic File Logger (`memory/logs/diag_YYYYMMDD.log`)
- **Mục tiêu:** Bắt trọn các lỗi mà `WS Inspector` không thấy: từng bước `auto_login.py` (che 100% mật khẩu), lỗi Python/Qt ngầm (`sys.excepthook`, `threading.excepthook`, `qInstallMessageHandler`), lỗi JS/WebEngine (`ErrorMessageLevel`, `loadFinished=False`, `renderProcessTerminated`), chẩn đoán chuyển pha module (`🎣 Câu`, `🛡 Né Boss`, `⭐ Tinh anh`), và sao lưu tự động `LogPanel`.
- **UI:** Thêm nút **`📂 Mở log lỗi`** cạnh nút `Xóa log` ở `LogPanel`. Tự xoay vòng theo ngày (tối đa 5MB/file, giữ 5 file).

### 2. 📜 Dọn Log Nhặt Đồ + Báo Cáo Thưởng Boss (Loot thưởng + EXP/Tu vi)
- **Bỏ log nhặt đồ vô chủ:** Xóa dòng `💰 Tự nhặt đồ vô chủ #...` trong `src/modules/auto_helper.py` (vẫn giữ nguyên tính năng tự nhặt).
- **Thêm báo cáo thưởng Boss vào Log:**
  - Khi nhận `RECV 0x5a` (`boss_killed`) trong vùng đang đánh Boss:
    - Chụp **delta Tu vi (`ch.tu_vi`)** từ gói `RECV 0x5e` ngay lúc Boss chết → ghi rõ `+X Tu vi` từ Boss.
    - Gom các thông báo thưởng trực tiếp từ Boss trong `RECV 0x51` (VD: `Nhận Thiên Cơ Châm từ boss.`, `+1 Thiện duyên`, `+588 linh thạch`, `+1 Mảnh...` trong cửa sổ 3s sau `boss_killed` — không phải thông báo `0x4e` đồ rơi dưới đất) thành **1 dòng tổng kết gọn đẹp** trong Log!

### 3. 🔮 Nâng cấp Ô `Thiên Cơ & Tin Nhanh` (Riêng từng Tab + Báo Quái Tinh Anh + Đủ mọi Tab)
- **Nguyên nhân thiếu tin ở một số tab:**
  - `SidebarWidget._notice_dedup` đang dùng key toàn cục `f"{category}:{msg}"` (chống trùng 6s cho cả 6 tab → nếu Tab 1 nhận tin thì Tab 2..6 bị nuốt mất!).
- **Phương án sửa:**
  - Lưu lịch sử tin **riêng theo từng `slot_key`** (`Dict[str, List[str]]`) + tự động chuyển nội dung ô **`🔮 Thiên Cơ & Tin Nhanh`** theo **tab nhân vật đang chọn (`focused_slot`)** (hiển thị rõ tên tab đang xem trên tiêu đề ô, VD: `🔮 Tin Nhanh · CS11`).
  - Đẩy thêm sự kiện **phát hiện Quái Tinh Anh (`0x49`)** vào ô Tin Nhanh của đúng tab đó (tên Tinh Anh, cấp, máu, khoảng cách ô).
  - Chống trùng **theo từng `slot_key`** thay vì toàn cục → 100% mọi tab đều lưu đủ tin của riêng mình!

### 4. 🎣 Vá triệt để Module `🎣 Câu cá` theo giao diện mới (Hình 1–5)
- **Nguyên nhân gốc đã tìm ra từ `115346.json` + Hình 1–5:**
  1. Game vừa đổi giao diện câu cá sang **nền trong suốt** (nhìn thấy cây cỏ xanh ngay sau thanh kéo ở Hình 3!). Code `v3.8` kiểm tra `has_bar` ngay trong trạng thái `WAITING` → bụi cây xanh sau thanh kéo làm nhận nhầm đang kéo ngay sau `123ms` → bấm `Space` sớm → *"Hụt, cá đã nhả mồi"* liên tục!
  2. Nút `Chờ cá cắn (Space)` (Hình 3) có màu nâu-cam trầm, trong khi nút `BẤM!` (Hình 4) bật **cam rực sáng**.
- **Phương án sửa triệt để:**
  - **B1 (Quăng cần):** Giữ `Space` tụ lực (`0.55–0.92s` ngẫu nhiên) rồi thả → đợi `RECV 62 9a 02 01`. *(Ghi chú: nhấn thả nhanh chỉ làm phao rơi gần bờ 2 ô — miễn rơi trúng nước vẫn câu được, nhưng giữ ~0.6–0.9s giúp phao ra giữa mặt nước chắc chắn trúng nước).*
  - **B2 (Chờ cá cắn — `WAITING`):** **TUYỆT ĐỐI KHÔNG** kiểm tra `has_bar` khi đang chờ (tránh 100% bụi cây xanh xuyên nền!). Chỉ theo dõi nút góc dưới-phải (`x >= 68%, y >= 65%` ROI): khi chuyển từ nâu trầm (`Chờ cá cắn (Space)`, `R≈125`) sang **cam rực (`BẤM!`, `R >= 205, 110 <= G <= 170, B <= 55, R - B >= 165`)** → chờ phản xạ người `170–290ms` rồi bấm `Space`!
  - **B3 (Kéo vùng xanh — `REELING`):** Chỉ vào pha `REELING` khi nhận **`SEND 15 9d 02`** (hoặc sau khi bấm `BẤM!`). Siết bộ lọc vùng xanh sang **xanh ngọc/mint sáng đặc trưng của thanh kéo** (`G >= 160, G - R >= 55, B >= 85`, không ăn màu xanh lá đậm của cây rừng) + điều khiển `Space` nhịp người tự nhiên!

### 5. ⭐ Vá & Nâng cấp `Săn Quái Tinh Anh` + Ưu tiên Boss + Tìm quái tương tự
- **Nguyên nhân chưa chạy ở `G1S1`:**
  1. Nếu nhân vật vừa tele/vào map chưa đi bộ bằng tay (`SEND 0x09`), `self._slot_pos[slot_key]` có thể rỗng → `handle_elite_spawns` thoát sớm! Cần lấy thêm tọa độ khởi đầu từ `RECV 0x44` / `RECV 0x46`.
  2. Nếu tab đang bật `🏃 Theo ĐT` thì `is_following` chặn săn Tinh Anh (đúng thiết kế, chỉ acc Đội trưởng hoặc acc treo solo mới săn).
- **Ưu tiên đánh Boss & Tự giữ tầm đánh Boss (mới):**
  - Trước khi kích hoạt chạy săn Tinh Anh (và trong mỗi tick `chase`), kiểm tra nếu trong **Map & Khu hiện tại đang có Boss sống** (`_live_bosses` từ `0x58` HOẶC có vùng chiêu `0x59` gần đây) → **tuyệt đối KHÔNG rời đi săn Tinh Anh**, ưu tiên đánh Boss!
  - **Không dí sát chân Boss (giữ khoảng cách an toàn):** Khi bám Boss, dừng tiến khi `dist <= 260px` (~4 ô), chỉ tiến lại khi Boss đi xa `> 340px` (~5.3 ô), và nếu Boss áp sát `< 160px` thì lùi/lách nhẹ ra tầm `220–260px`.
  - **Tự xác nhận bám Boss khi vào tầm Boss:** Nếu ô đang bật **`🛡 Né Boss`** (không bật `🏃 Theo ĐT`) và tiến vào tầm hiện thanh máu Boss (`<= 650px` ~ 10 ô so với Boss `0x58` cùng Map/Khu, hoặc nhận `0x59` từ Boss) → tự động kích hoạt bám giữ khoảng cách với Boss, và tự thả ngay khi Boss chết (`0x5a`) hoặc rời xa `> 950px`!
- **Quái tương tự Quái Tinh Anh:**
  - Qua kiểm tra toàn bộ gói `0x49` trong chuỗi capture `G1S1` (`120135..121114`), các quái thường (`Độc Long Tích Dịch`, `Kim Sa Thi Vương`, `Sa Lân Tích Dịch`) không có tiền tố đặc biệt; các nhóm quái đặc biệt cùng hệ `0x49` gồm: **`Tinh anh ...`** (quái tinh anh bãi farm), **`「Truy nã」...`** (Boss truy nã), và các **Thủ lĩnh / Yêu Vương / Hộ Bảo** khi có sự kiện map. Có thể hỗ trợ mở rộng thêm nhận diện `Hộ Bảo` / `Thủ lĩnh` nếu cần.

### 6. 💰 Hệ thống Nổ Hũ / Loot To liên kết trực tiếp với Chợ (`>= 30.000` linh thạch) + Lưu lịch sử giá cầu mua
- **Vấn đề hiện tại:** Danh sách Tầng S/A tĩnh báo nhiều món giá rẻ/rác.
- **Phương án mới:**
  - Nối thẳng bộ lọc Nổ Hũ (`0x51`) vào dữ liệu **`bid` (giá cầu mua cao nhất) / `avg_price` của `MarketScannerModule` (`memory/market_cache.json`)**:
    - **Chỉ hiện Toast & ghi Nhật ký Nổ Hũ khi giá cầu mua (`bid`, hoặc `avg_price` nếu chưa có bid) `>= 30.000` linh thạch** (có thể thêm ô chỉnh ngưỡng linh thạch trong cài đặt, mặc định `30.000`).
    - Giữ ngoại lệ chỉ cho vài món cực hiếm vô giá không có trên chợ (nếu có).
  - **Lưu lịch sử giá cầu mua của Chợ (`memory/market_bid_history.json`):**
    - Mỗi lần quét Chợ (`RECV 0x73 04`), ghi snapshot `(timestamp, bid, ask, avg_price, vol)` theo ngày/giờ cho các món có giao dịch (giữ gọn 30 ngày gần nhất) để theo dõi xu hướng tăng/giảm giá cầu mua!

### 7. ⚡ Giảm lag triệt để khi mở Tab Phân Tích Chợ (`src/modules/market_scanner.py`)
- **Nguyên nhân gây lag:** Khi bật tab `📈 Chợ` hoặc nhận gói `0x73 04` (~229 món), Qt dựng lại toàn bộ 229 dòng × nhiều cột (`setSortingEnabled(True)` đang bật trong lúc chèn dòng → gây sort lại 229 lần liên tiếp, cộng với tạo mới hàng trăm `QTableWidgetItem` + `setStyleSheet`!).
- **Phương án tối ưu:**
  - Tắt `setSortingEnabled(False)` & `setUpdatesEnabled(False)` trước khi đổ bảng, bật lại 1 lần duy nhất ở cuối.
  - Chỉ vẽ lại bảng Chợ khi tab `📈 Chợ` đang thực sự được chọn (`isVisible()`), còn khi đang ẩn chỉ cập nhật cache RAM/JSON.
  - Debounce ô tìm kiếm lọc Chợ `150ms` (không vẽ lại bảng theo từng ký tự gõ).

### 8. 🎯 Nghiên cứu `Khóa mục tiêu vào Boss` (`G1S1`)
- **Kết quả kiểm tra 7 file capture `G1S1` (`120135_p01..121114`):**
  - Toàn bộ gói `SEND` chỉ gồm `0x09` (đi), `0x0a` (đánh — có nhúng `target_eid` như `900092`), `0x0b`, `0x0c`, `0x0f`, `0x11`, `0x15`, `0x16`, `0x1e`, `0x28`.
  - **Không có gói WebSocket nào cho thao tác bấm chuột giữa khóa mục tiêu** — việc khóa mục tiêu xử lý **100% phía Unity client**!
  - **Phương án khả thi thay thế (nếu muốn):** Không thể gửi gói WS để ép Unity khóa, nhưng khi bật **`👹 Theo Boss`**, nhân vật đã luôn tiến sát Boss (`<= 185px`) để `Auto Combat (H)` ưu tiên đánh Boss; hoặc có thể thử gửi **1 cú click chuột giữa (middle-click) vào tâm Boss trên canvas** nếu người dùng muốn thử nghiệm (cần lưu ý rủi ro camera/zoom khi Boss di chuyển).

### 9. 🌀 Công tắc tổng `Dịch chuyển` cho toàn nhóm
- Thêm công tắc tổng **`🌀 Dịch chuyển`** (`summon_master_enabled`) trên Top Toolbar & trong tab `🤖 Auto` (đồng bộ 2 chiều, giống hệt **`🏃 Theo ĐT`** và **`🛡 Né Boss`**) → 1 bấm tắt/mở nhận lệnh dịch chuyển của Đội trưởng cho cả nhóm mà không mất tick từng ô!

### 10. 🔥 Vá lỗi Quét Máu Boss Toàn Thế Giới (`0x58`) + Gỡ `Quét Khu` thừa
- **Nguyên nhân gốc đã tìm ra (`raw58=738, parsed58=0`!!):**
  - Trong `src/packet_decoder.py` (`_parse_world_bosses_0x58`), sau byte `in_combat` là **5 byte cố định** (gồm `float32` 4 byte thời gian giao chiến Boss + 1 byte cờ), **KHÔNG phải 5 varint**!
  - Khi có **bất kỳ 1 con Boss nào trên toàn server đang bị đánh (`in_combat=1`)**, `float32` khác 0 làm `_read_varint` đọc lệch byte → `off != len(sub)` → **vứt bỏ 100% toàn bộ gói `0x58`** → bảng Boss toàn thế giới không hiển thị / không cập nhật!
- **Phương án sửa:**
  - Sửa `for _p in range(5): _read_varint(...)` thành **`off += 5`** → lập tức giải mã chuẩn **100% mọi Boss ở mọi Khu trên toàn thế giới** kèm thanh % máu realtime!
  - Gỡ bỏ nút/cơ chế `🔄 Quét Khu` (`0xaa`) dư thừa khỏi `src/modules/boss_radar.py`, tập trung hiển thị gọn đẹp toàn bộ Boss sống toàn server theo từng Khu & % máu.

### 11. 🔍 Nâng cấp `WS Inspector` (Nâng trần dung lượng + Quản lý file + Đặt tên dễ hiểu)
- **Giới hạn hiện tại (2 tầng):**
  - `ws_hook.py` (JS → IPC): `MAX_BYTES = 65.536` (**64 KB** / 1 gói tin đơn lẻ).
  - `ws_inspector.py` (lưu hex ra JSON): `raw[:16384]` (**16 KB** / 1 gói tin đơn lẻ — gói > 16 KB bị cắt đuôi).
  - Số gói mỗi file: tự cắt mỗi **4.000 gói** (~5–11 MB/file để lưu `<30ms` không giật game).
- **Phương án nâng cấp:**
  - Nâng trần **mỗi gói tin đơn lẻ** khi bật ghi Inspector từ **16 KB (lưu) / 64 KB (IPC)** lên **`512 KB`** (`524.288 bytes` — gấp 32 lần mức lưu cũ; đủ chứa trọn vẹn mọi gói lớn nhất của game mà không gây treo IPC Chromium).
  - **Đặt tên file dễ phân biệt:** `ws_<TênNhânVật>_<SlotKey>_<YYYYMMDD_HHMMSS>[_p01].json` (VD: `ws_Megumi_G1S1_20261206_123000_p01.json`, `ws_CS11_G1S2_20261206_123510.json`).
  - **Danh sách file capture ngay trong tab `🔍 WS`:** Hiển thị danh sách các file `.json` đang có trong `memory/captures/` (kèm dung lượng MB, số gói, nút **`🗑 Xóa đã chọn`** và **`🧹 Xóa cũ`**) để dọn dẹp trực tiếp trong tool!

---

## ĐÁNH GIÁ RỦI RO & THỨ TỰ TRIỂN KHAI ĐỀ XUẤT

| Đợt | Nội dung | Rủi ro & Kiểm soát |
|---|---|---|
| **Đợt 1 (Ưu tiên cao — Vá lỗi trực tiếp)** | • **#10 Vá `0x58` Boss toàn thế giới** (`off += 5`) & bỏ Quét Khu<br>• **#4 Vá `🎣 Câu cá`** theo giao diện mới (Hình 3–5)<br>• **#5 Vá `⭐ Săn Tinh Anh`** (lấy tọa độ `0x44` + ưu tiên Boss)<br>• **#9 Công tắc tổng `🌀 Dịch chuyển`**<br>• **#2 Dọn log nhặt đồ + báo cáo thưởng & EXP Boss** | Rủi ro thấp; kiểm chứng trực tiếp bằng replay 100% trên `120135_p01..121114` & `115346` trước khi bàn giao. |
| **Đợt 2 (Tối ưu UI, Chợ, Tin Nhanh & Chẩn đoán)** | • **#3 Ô `🔮 Thiên Cơ & Tin Nhanh`** riêng từng tab + báo Tinh Anh<br>• **#6 Nổ Hũ theo giá Chợ `>= 30.000`** + lưu lịch sử giá cầu mua<br>• **#7 Giảm lag tab `📈 Chợ`**<br>• **#11 Nâng cấp `🔍 WS Inspector`** (512KB + tên file rõ + danh sách/xóa file)<br>• **#1 Diagnostic File Logger** (`memory/logs/diag_YYYYMMDD.log`) | Tách bạch từng module, đảm bảo không tăng CPU/IPC nền khi treo 6 tab. |
