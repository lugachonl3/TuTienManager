# Kế hoạch hàng đợi thực thi — Sửa Theo Đội Trưởng & Tự giải Cổ Bi Tàn Văn

> **Trạng thái:** Đã phân tích đầy đủ từ capture thực tế — **xếp hàng đợi chờ lệnh thực thi**.

---

## Hạng mục 1: Sửa lỗi delay & quay đầu 180° mất phương hướng khi **Theo Đội Trưởng (`CS11`)**
- **Nguồn phân tích:**
  - `memory/captures/ws_CS11_G1S2_20261220_134953_p01.json`: **87 cú Dash (`0x28`), tb `230px`** → **`26/84` lần (`31%`)** quay ngược 180° trong `0.8s` ngay sau khi đáp.
  - `memory/captures/ws_CS11_G1S2_20261220_135853.json`: **86 cú Dash (`0x28`), tb `232px`** → **`29/85` lần (`34%`)** quay ngược 180° trong `0.8s` ngay sau khi đáp.
- **4 nguyên nhân gốc (`src/modules/auto_helper.py` dòng 5693–5938):**
  1. Dấu chân `_leader_trail` ghi cách nhau `110px`, bán kính qua điểm `115px`, nhưng **Shift Dash phóng `230px`** → đáp quá điểm `120–140px`, vòng `while` không bỏ qua → CS11 **chạy lùi 180°** chạm lại waypoint cũ rồi mới chạy tiếp.
  2. `_leader_trail` lưu 45 điểm (~5.000px) và không nhảy cóc về phía trước → Follower đi lặp lại vòng lịch sử cũ dù Đội trưởng đã đổi hướng / tele cùng map.
  3. Độ trễ `0x09` (~6Hz, `med=166ms`, `p95=250ms`) + ngưỡng đứng yên `150px` → tổng delay phản ứng `~450–600ms`.
  4. Click gỡ kẹt (`0.60s`) & lách vuông góc (`1.25s`) nhắm vào waypoint cũ đã lướt qua và đảo chiều `sign = -sign` liên tục.
- **Giải pháp thực thi:**
  - Forward-skip trên `_leader_trail`: luôn bỏ qua mọi dấu chân đã ở sau lưng (`dot <= 0`), tăng bán kính ăn điểm `115px → 185px`, và sau mỗi cú Dash tự bỏ qua mọi điểm trong `280px` phía sau hướng Dash.
  - Khi `dist_to_leader <= 420px` đi **thẳng tới Đội trưởng** (chỉ bám trail khi xa hơn hoặc kẹt tường).
  - Reset `_leader_trail` khi Đội trưởng nhảy đột ngột `> 650px` (tele / rời phụ bản / hồi sinh cùng map).
  - Giảm ngưỡng bắt đầu chạy từ `150px → 105px` (giữ dừng `<= 75px`) để giảm delay phản xạ.

---

## Hạng mục 2: Tự trả lời **Cổ Bi Tàn Văn** (ngũ hành tương sinh / tương khắc)
- **Nguồn phân tích:** `memory/captures/ws_CS11_G1S2_20261220_141239.json`
  - `#27` (`14:12:04.904`): `SEND 0x13 b6 09` (`nid = 603`, tọa độ `2144, 1056`) — lục soát **Cổ Bi Tàn Văn**.
  - `#86` (`14:12:08.783`): `RECV 0x51`:
    ```text
    Lục soát Cổ Bi Tàn Văn: 1 Địa Giai Tàn Quyển. Tầm kinh hôm nay còn 4/5 lượt.
    Bi văn: "... sinh Thủy?" Chạm vào phù văn đúng bên bia trong 120 giây.
    ```
  - `#489` (`14:12:35.918`): `SEND 0x13 c6 09` (`nid = 611`, tọa độ `2144, 1184` — cách bia `128px`) — chạm phù văn đáp án **Kim**.
  - `#510` (`14:12:37.428`): `RECV 0x51`:
    ```text
    Phù văn Kim sáng rực, bia lộ thêm: 1 Huyền Giai Tàn Quyển.
    ```
- **Bộ giải Ngũ Hành 100% chính xác (đủ cả 4 dạng câu hỏi):**
  - Tương sinh: `Mộc → Hỏa → Thổ → Kim → Thủy → Mộc`
    - `"... sinh X?"` → trả lời phần tử sinh ra `X` *(vd `"... sinh Thủy?"` → **`Kim`**)*
    - `"X sinh ...?"` → trả lời phần tử được `X` sinh *(vd `"Kim sinh ...?"` → **`Thủy`**)*
  - Tương khắc: `Mộc → Thổ → Thủy → Hỏa → Kim → Mộc`
    - `"... khắc X?"` → trả lời phần tử khắc `X`
    - `"X khắc ...?"` → trả lời phần tử bị `X` khắc
- **Cơ chế tự động đề xuất:**
  1. **Trong `src/packet_decoder.py`:** bắt câu hỏi từ `RECV 0x51` khớp regex `Bi văn:\s*"([^"]+)"` → xuất `tan_van_riddle` (câu hỏi + `answer_elem` đã giải sẵn).
  2. **Lưu tọa độ bia & tìm phù văn đáp án:**
     - **Điểm cần xác nhận nốt:** trong file `141239.json` không có gói `0x57` chứa `nid = 611` (`c6 09`) vì 3 phù văn trên mặt đất được gửi ở thời điểm chuyển/load hoặc nằm trong gói khác chưa bắt được chuỗi `"Kim"`.
     - **Hai phương án tương tác:**
       - **Phương án A (100% gói tin WebSocket):** ghi 1 đoạn ngắn lúc vừa **đi tới 1 bia mới từ xa** để lấy đúng opcode spawn 3 phù văn (`nid` + `x, y` + `element`) → chạy tới đúng tọa độ phù văn đáp án và gửi **`SEND 0x13 <rune_nid>`** chính xác 100% không phụ thuộc màn hình.
       - **Phương án B (Hiển thị đáp án tức thì ngay khi mở bia):** ngay khi `RECV 0x51` hiện `Bi văn: "..."`, tool **hiện Toast + log đáp án chữ to** (vd: `📜 Cổ Bi Tàn Văn: "... sinh Thủy?" → ĐÁP ÁN: KIM`) để bạn không cần suy nghĩ, chỉ việc chạm đúng phù văn — làm được ngay lập tức không cần chờ capture mới.
- **Thứ tự hàng đợi thực thi:**
  1. Thực thi **Hạng mục 1** (Sửa Theo Đội Trưởng `CS11` — dứt điểm quay đầu 180° sau Dash & giảm delay).
  2. Thực thi **Hạng mục 2** (Bộ giải Ngũ Hành + bắt `Bi văn` & báo đáp án tức thì; nếu bổ sung được gói spawn 3 phù văn sẽ nâng cấp luôn tự chạy tới gửi `SEND 0x13 <rune_nid>`).
