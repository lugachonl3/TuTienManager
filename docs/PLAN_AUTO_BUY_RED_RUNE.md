# Kế hoạch: Tự động canh & mua **Linh Văn Đỏ** trên Sạp cá nhân (Hoán Bảo Đài)

> **Trạng thái:** Đã giải mã & xác thực giao thức 100% — **chờ lệnh thực thi**.
> **Nguồn mẫu:** `memory/captures/ws_Megumi_G1S1_20261219_130622.json` (`#59`, `#92`, `#93`, `#97`, `#98`) & `ws_Megumi_G1S1_20261219_124754.json` (`#10`).

---

## 1. Giao thức Sạp cá nhân (đồ lẻ, không xếp chồng)

### A. Quét toàn bộ Linh Văn Đỏ đang treo bán (`SEND 0x80`)
```text
80 01 00 00 00 00 01 00 01 00 00 00 00 00 01 08 01
```
- `cat = 0x08` quét toàn bộ tab **Linh Văn Đỏ** (dải ID `7700..7799`).

### B. Danh sách trả về (`RECV 0x81 01`)
Header: `81 01 <zz(total)> <zz(page)> <u8(count)>`
Mỗi món gồm:
- `zz(listing_id)` — mã niêm yết duy nhất của món lẻ
- `zz(item_id)` — ID vật phẩm (`7700..7799` là Linh Văn Đỏ)
- `u8(meta_len) + utf8(meta)` — vd `U13_0_2097152_0_22_35~0.0.`
- `zz(price)` — giá bán (Linh Thạch)
- `u8(flag)` — loại tiền (`0` = Linh Thạch)
- `zz(ts1), zz(ts2)` — mốc thời gian đăng / hết hạn

### C. Lệnh mua 1 món lẻ (`SEND 0x15 da 01 03`)
Đã xác thực thực tế trên gói `#92`:
```text
15 da 01 03 <zz(listing_id)> <zz(flag=0)> <zz(price)>
```
Ví dụ `#92`:
- Trước mua (`#59`): `lid=55626`, `iid=21209`, `price=300`, `flag=0`
- Gửi (`#92`): `15 da 01 03 94 e5 06 00 d8 04` → `['0x15', 109, -2, 55626, 0, 300]`
- Phản hồi (`#97`): `RECV 0x62 da 01 01` (**ACK OK**), `lid=55626` biến mất khỏi danh sách `0x81 01`
- Kết quả (`#98`): `21209*1@327` vào thẳng hành trang Megumi

> **Cơ chế an toàn sẵn có từ server:**
> - Gói mua khóa cứng **`listing_id` + `flag=0` (Linh Thạch) + `price`**.
> - Chỉ khớp đúng món lẻ đó với đúng mức giá `<= max_price`, **tuyệt đối không đụng tới hàng xếp chồng (`0x73`)** và không mua hớ giá cao hơn.

---

## 2. Thiết kế triển khai trên `src/modules/market_scanner.py`

1. **Cấu hình lưu lại (`self.cfg`):**
   - `auto_buy_enabled`: `bool` (mặc định `False`)
   - `auto_buy_slot`: `str` (`slot_key` của nhân vật sẽ chi Linh Thạch, vd `G1S1`)
   - `auto_buy_keep_lt`: `int` (ngưỡng Linh Thạch tối thiểu giữ lại an toàn, tùy chọn — vd `0` hoặc nhập tay)
   - `auto_buy_bought_lids`: giữ tập `_bought_lids` trong phiên để chống bắn lệnh mua trùng 1 `listing_id`

2. **Giao diện (nằm gọn trong khung Watchlist của tab `📈 Chợ`):**
   - Hàng mới ngay dưới hàng Preset:
     - Checkbox **`🛒 Tự mua LVĐ`** (mặc định TẮT, màu đỏ/cam nổi bật, tooltip cảnh báo chỉ mua Linh Văn Đỏ `7700..7799` khớp danh sách Watchlist & `price <= max_price`).
     - Dropdown **`Acc mua`** liệt kê các cửa sổ đang cấu hình/mở (chọn đúng nhân vật dùng Linh Thạch).
     - Ô nhỏ **`Giữ LT`** (Linh Thạch tối thiểu phải chừa lại — để trống = không giới hạn).

3. **Logic tự mua trong `update_stall_listings()`:**
   - **Điều kiện bắt buộc (AND toàn bộ):**
     1. `auto_buy_enabled == True`
     2. `7700 <= item_id <= 7799` (**chỉ Linh Văn Đỏ**, loại bỏ 100% đồ xếp chồng & trang bị thường)
     3. `flag == 0` (trả bằng Linh Thạch, bỏ qua món bán bằng đơn vị tiền khác)
     4. Khớp **tên/ID** với 1 dòng trong `watchlist` **và** dòng đó có **`max_price > 0`** (không cho tự mua nếu để trống giá trần!)
     5. `0 < price <= max_price`
     6. `listing_id` chưa nằm trong `_bought_lids`
     7. Nhân vật được chọn (`auto_buy_slot`) đang mở cửa sổ & (nếu có số dư LT đọc được từ `0x5e` và đặt `keep_lt > 0`) thì đủ `lt - price >= keep_lt`
   - Khi thỏa mãn:
     - Thêm `lid` vào `_bought_lids` ngay lập tức (chống spam trùng).
     - Xây gói: `b"\x15\xda\x01\x03" + encode_zigzag_varint(lid) + b"\x00" + encode_zigzag_varint(price)`.
     - Gửi qua `buyer_slot.send_ws_bytes(pkt)`.
     - Ghi log rõ ràng (`[Chợ] 🛒 Đã gửi lệnh mua <Tên> giá <price> LT (lid=#<lid>) bằng [<Tên acc>]`) + bắn Toast thông báo.
     - (Tuỳ chọn an toàn) Nếu mua xong có `RECV 0x62 da 01 01` → ghi log xác nhận thành công; nếu thất bại → ghi log cảnh báo.

4. **Kiểm tra trước khi dùng:**
   - Cập nhật `src/packet_decoder.py` (chuyển thêm field `flag` trong dict listing của `0x81 01` nếu chưa có) + `src/modules/market_scanner.py` + `src/main.py` (nếu cần nối ACK `0x62 da 01`).
   - Ghi nhận vào `docs/CHANGELOG.md` sau khi triển khai.
   - Chạy `py_compile` kiểm tra sạch 27/27 file.
