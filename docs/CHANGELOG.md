# TuTienManager — Change Log

> **Quy tắc bắt buộc:** Mọi thay đổi (thêm mới, nâng cấp, sửa lỗi, hay **gỡ bỏ tính năng không còn dùng**) đều phải được ghi vào tài liệu này theo thứ tự mới nhất ở trên cùng để tránh bỏ sót thông tin và tránh tái phát lỗi khi phát triển lâu dài.

---

## [v7.126] — 2026-12-29
### Vá lỗi bấm `🏪 Sạp` bị báo trùng món cũ + Tự vét lại sạp góc bị trượt & báo rõ sạp sót
- **`src/modules/market_scanner.py`:**
  - Gỡ bỏ `self._bazaar_alerted.clear()` trong `_request_bazaar_scan()` để bấm nút **`🏪 Sạp`** không còn báo trùng các món cũ đã báo (chỉ xóa cache báo khi người dùng bấm nút **`🧹`** dọn danh sách Lọc Đồ).
  - Nâng timeout sạp góc (`7.5s → 9.5s`, `4 → 6` lần thử), tự động đưa sạp nào lỡ trượt vào cuối hàng đợi để **vét lại 1 lượt**, ghi rõ `BAZAAR_WALK_RETRY` / `BAZAAR_WALK_MISS` / `BAZAAR_WALK_DONE` vào Catch Log và báo chính xác `Quét đủ X/X sạp (0 sót)` hoặc liệt kê rõ số sạp bị sót.

---

## [v7.125] — 2026-12-29
### Nút dọn `🧹` danh sách Lọc Đồ reset toàn bộ cache đã thấy của Chợ + Ghi Catch Log cho HBĐ + Vá lỗi nút tắt Khai Khẩu
- **`src/modules/market_scanner.py`:**
  - Nút **`🧹` (Dọn danh sách Lọc Đồ)** giờ đồng thời xóa sạch bộ nhớ đã thấy của Chợ (`_seen_stall_lids`, `_bazaar_alerted`, `_bazaar_icon_alerted`, `_bazaar_scanned_ts`, giữ nguyên an toàn `_bought_lids`/`_pending_buy`) và kích hoạt quét lại ngay để mọi món dù cũ hay mới đều được báo lại đủ 1 lượt.
  - Bổ sung ghi dấu vết `HDB_SCAN` và `HDB_0x81` vào `memory/logs/market_catch_YYYYMMDD.log` để dễ kiểm chứng chu kỳ quét trang bị & Linh Văn Đỏ trên Hoán Bảo Đài.
- **`src/modules/auto_helper.py`:** Vá lỗi `AttributeError: '_kk_active_slots'` khi bấm tắt nút tổng `⚡ Khai khẩu`.

---

## [v7.124] — 2026-12-29
### Phân biệt tuyệt đối trong Tiên Khư (`0x96 sub 3/4/5`) vs ngoài Tiên Khư (`0x96 sub 0/1/2/6` & `map_id != 218`)
- **`src/packet_decoder.py`, `src/main.py`, `src/modules/tien_khu_compass.py`:**
  - Vá lỗi `0x96` các trạng thái ngoài Khư (`0x01` mở UI 105B, `0x02` đang xếp hàng ở Thành/Map thường 110B, `0x06` bảng tổng kết 375B) bị nhận nhầm thành đang trong Tiên Khư chỉ vì `len > 80`.
  - Chỉ bật `tien_khu_active = True` với `0x96 sub 3/4/5` (đang thực sự trong trận). Ngay khi nhận `0x96 sub 0/1/2/6` hoặc đổi sang `map_id != 218`, gọi `handle_tien_khu_inactive` tắt ngay Radar nổi & dọn sạch địch/Bo cũ.
- **`tests/test_behaviors.py`:** Bổ sung kiểm chứng `0x96 02` (xếp hàng) & `0x96 06` (tổng kết) trong `test_29`.

---

## [v7.123] — 2026-12-29
### Vá nóng lỗi chuông Sáo Trúc Tiên Hiệp (`xianxia_flute`) kêu liên tục ngoài Tiên Khư
- **`src/modules/tien_khu_compass.py`:** Gỡ bỏ việc `handle_tien_khu_enemies` tự gia hạn cờ `_in_tk_until` từ gói `0x46` (khiến nhân vật đứng ở Chợ Trời / Thành / Boss bị nhận nhầm là đang trong Tiên Khư và kích hoạt chuông cảnh báo địch áp sát mỗi 6 giây). Chỉ cho phép theo dõi địch & phát chuông cảnh báo khi thực sự có gói Tiên Khư (`0x96`/`0x97`) và nâng cooldown chuông lên `12s`.

---

## [v7.122] — 2026-12-29
### Loại trừ 100% sạp của bản thân (HBĐ & Chợ Trời) + Đọc khớp lệnh từ Lịch sử (`RECV 0x73 05`) thay vì báo lại đồ bán từ lâu trong sạp
- **`src/modules/market_scanner.py`:**
  - Tự động thu thập tên toàn bộ các account của bạn (`_get_my_account_names`) để bỏ qua 100% sạp của chính mình khi quét Icon Sạp (`0x9B 0x00`) và quét Chi Tiết Sạp (`0x9B 0x01`) tại Chợ Trời.
  - Tự động lưu danh sách `listing_id` đang treo trên sạp HBĐ của chính mình (`record_my_hdb_listings` từ `0x81 02`) để loại trừ tuyệt đối khỏi báo kèo ngon / LVĐ khi quét `0x81 01`.
- **`src/decoder/economy.py`, `src/packet_decoder.py`, `src/main.py`:**
  - Sửa `my_stall_listings` (`0x81 02`): CHỈ báo món vừa bán xong & đang **chờ nhận tiền** (`unclaimed=True`), tuyệt đối không báo lại các món đã bán & nhận tiền từ lâu vẫn nằm trong sạp.
  - Giải mã mới gói **`RECV 0x73 05`** (**Lịch sử giao dịch Hoán Bảo Đài**), lọc và báo rõ các giao dịch Bán/Mua mới khớp trong vòng 30 phút gần nhất kèm tên món, số lượng, giá và giờ khớp cho từng account.
- **`tests/test_behaviors.py`:** Bổ sung `test_30_ignore_own_stalls_and_parse_0x73_05_history`.

---

## [v7.121] — 2026-12-29
### Vá nhầm Linh Văn thường thành Linh Văn Đỏ khi quét Icon Sạp + Catch Log Chợ + Báo live phiên quét theo nhân vật
- **`src/modules/market_scanner.py`:**
  - **Vá phân loại Linh Văn Đỏ (`_classify_bazaar_icon`):** Chỉ nhận tiền tố `ef_lv_do_*` (`hop_linh_van_do` / `linh_van_do`) là **`🔴 Linh Văn Đỏ`**; loại bỏ hoàn toàn các Linh Văn thường (`ef_lv_hut_huyet`, `ef_lv_no_sau`, `ef_lv_chi_mang`...).
  - **Catch Log riêng cho Chợ (`📝 Log` + nút `📂`):** Ghi toàn bộ dấu vết quét Icon (`0x9B 0x00`), mã icon gốc trúng lọc, chuyển phiên nhân vật vào file `memory/logs/market_catch_YYYYMMDD.log` để dễ tra cứu khi có lỗi.
  - **Báo live trạng thái quét Chợ Trời (`_sync_bazaar_live_scanner` + nhãn `lbl_bz_live`):**
    - Im lặng tuyệt đối khi không có nhân vật nào ở Chợ Trời (Map 82).
    - Khi nhân vật bước vào chợ: báo kích hoạt quét trên `[TênAcc]`.
    - Khi nhân vật đang quét rời chợ mà vẫn còn acc khác ở chợ: tự động chuyển phiên và báo rõ `🔄 [AccCũ] đã rời Chợ Trời — tự động chuyển phiên quét sang [AccMới]`.
    - Khi nhân vật cuối cùng rời chợ: báo tạm dừng 1 lần duy nhất.
- **`tests/test_behaviors.py`:** Cập nhật `test_25_bazaar_icon_classifier_and_hdb_restore_0x80` kiểm chứng loại bỏ `ef_lv_hut_huyet`/`ef_lv_no_sau`/`ef_lv_chi_mang` và nhận chuẩn `ef_lv_do_thien_ly_hanh_van`.

---

## [v7.120] — 2026-12-29
### Nâng cấp toàn diện Tab `🧭 Tiên Khư` (Hồ sơ Địch + Mũi tên hướng chạy + Vòng Bo + Cảnh báo áp sát + PvP giàu thông tin)
- **`src/packet_decoder.py`, `src/decoder/social_life.py`, `src/main.py`:**
  - Nâng cấp giải mã `RECV 0x47` đọc rõ **Vũ khí + Bậc** (`Kiếm B3`, `Thương B3`, `Cung B3`, `Đao B3`...) và **Thú cưỡi** (`Cân Đẩu Vân`, `Phượng Hoàng`, `Bạch Trạch`, `Thanh Ngưu`, `U Bức`...).
  - Giải mã mới **Vòng Bo an toàn** từ `RECV 0x96` (`sub 3/4/5`: tâm `cx, cy`, bán kính `r`, phase) và chuyển tiếp sang `TienKhuCompassModule`.
  - Bỏ qua hoàn toàn `covat:` và `vat:` lộ thiên vô dụng trong `RECV 0x97`, nhận diện thêm `coduyen:` (`Cơ Duyên`).
- **`src/modules/tien_khu_compass.py`:**
  - **Radar & Hồ sơ Địch Thông Minh:** Tô màu địch theo mức độ nguy hiểm (**Đỏ** `≥ 6.5k HP`, **Vàng** trung bình, **Xanh lá** mềm `< 4k HP` hoặc `< 60% HP`), vẽ **mũi tên hướng chạy** realtime từ vận tốc `0x46`, hiện nhãn **Vũ khí + Max HP** ngay trên La bàn và dòng Địch gần nhất (kèm Thú cưỡi & trạng thái `🏃LAO TỚI!`).
  - **Vẽ Vòng Bo an toàn** (nét đứt xanh dương cắt gọn trong khung La bàn) + tách riêng bộ lọc **`🦴 Hòm Xác`** và **`🔵 Vòng Bo`**.
  - **Cảnh báo Địch Áp Sát (`🔔 Báo <20ô`):** Nháy viền đỏ La bàn nổi + phát âm báo nhẹ (tối đa `6s`/lần) khi có địch áp sát `< 20 ô` theo hướng lao tới hoặc địch khỏe `≥ 6.5k HP`.
  - **Báo Sát Thương PvP:** Gắn thêm **Vũ khí + Max HP** của đối thủ từ `0x47`/`0x46` vào từng dòng log sát thương & tử vong.
- **`tests/test_behaviors.py`:** Bổ sung `test_29_tien_khu_radar_bo_0x96_gear_0x47_and_skip_covat`.

---

## [v7.119] — 2026-12-29
### Tối ưu Dash tiếp tuyến thuần 1 chiều cho Thiên Lý Hành Vân + Vá lỗi `Đứng im` không spam skill + Công tắc tổng `⚡ Khai khẩu` (chỉ giữ thanh công tắc trên đầu)
- **`src/modules/auto/boss_combat.py`:**
  - **Tối ưu di chuyển & Dash cho Thiên Lý Hành Vân (`350px`, tránh "lắc tại chỗ"):** Đổi Dash dây cung cắt ngang tâm Boss (`try_s in (1, -1)` & lùi ngược `(-ux_r, -uy_r)`) sang **Dash tiếp tuyến thuần 1 chiều** (0° khi `< 165px`, cong nhẹ 15° khi `≥ 165px`, tuyệt đối không đảo 180°), làm mượt lực kéo tâm (`radial_pull` giảm biên độ) và tăng chu kỳ chạy dọc bờ lên `2,2–3,0s` để triệt tiêu các cú đảo chiều gắt `> 115°`.
  - **Vá lỗi `Đứng im` (`stand_still`) không tự spam skill:** Sửa lỗi `KeyError: 0` khi đọc `b[0]`/`b[1]` trên phần tử `dict` của `_get_live_boss_targets` sang `b["x"]`/`b["y"]`/`b.get("dist")` → khi có Boss trong bán kính `1400px`, acc phụ ở chế độ `Đứng im` sẽ tự xả liên tục `1–6 + F2` y hệt nút `⚡ Skill` (dùng để buff liên tục).
- **`src/main.py`, `src/modules/auto_helper.py`, `src/modules/auto/khai_khau.py`:**
  - Thêm nút công tắc tổng **`⚡ Khai khẩu`** trên thanh điều khiển đầu màn hình (`khai_khau_master_enabled`).
  - Xóa 4 checkbox công tắc tổng trùng lặp bên trong tab `🎮 Cửa sổ` của bảng điều khiển (`chk_follow_master`, `chk_dodge_master`, `chk_summon_master`, `chk_farm_master`), chỉ giữ duy nhất dãy công tắc tổng trên đầu màn hình cho gọn.
- **`tests/test_behaviors.py`:** Bổ sung `test_28_stand_still_boss_skill_spam_and_khai_khau_master`.

---

## [v7.118] — 2026-12-29
### Ẩn bảng điều khiển acc chưa mở ở tab `🎮 Cửa sổ` + Giải mã đầy đủ Chợ khớp lệnh & Đã bán HBĐ cho mọi acc
- **`src/modules/auto_helper.py`:** Trong tab `🎮 Cửa sổ` điều khiển tổng, chỉ hiển thị thẻ điều khiển của các cửa sổ đang bật (`slot.is_open == True`); các ô chưa bật tự động ẩn đi cho gọn và hiện lại ngay khi mở game.
- **`src/decoder/social_life.py`:** Vá lỗi `len >= 2` làm rơi mất số lượng 1 chữ số (`"1"`–`"9"`) trong gói `RECV 0x51` (`server.exchange_service.filled.hoan_bao_dai_doi`), hiển thị rõ `💰 Chợ khớp lệnh: ×<SL> <Tên món> · <Giá> LT`.
- **`src/decoder/models.py`, `src/decoder/economy.py`, `src/packet_decoder.py`:**
  - Nạp thêm bảng `_UNIQUE_ID_TO_NAME` (tên Đồ Đỏ Truyền Kỳ `U<id>_` như `U8 → Huyết Nguyệt Vô Thân Y`, `U41 → Cửu Thiên Lôi Kích`) và helper `resolve_market_item_name`.
  - Giải mã mới gói `RECV 0x81 02` (danh sách Sạp cá nhân đang treo / đã bán / chờ nhận tiền của từng acc).
- **`src/main.py`, `src/sidebar_widget.py`:** Phát thông báo Chợ khớp lệnh (`0x51`) và Đã bán HBĐ (`0x81 02`) đầy đủ cho **mọi account** (không chỉ acc đang focus như Megumi): vừa ghim vào Tin Nhanh riêng của acc đó (`💰` màu xanh lá), vừa ghi Log tổng kèm `[TênAcc]`, vừa bật Toast báo rõ tên món & giá bán.
- **`tests/test_behaviors.py`:** Bổ sung `test_27_market_filled_0x51_and_my_stall_0x81_02`.

---

## [v7.117] — 2026-12-29
### Gộp toàn bộ thông báo đồ ngon thành 2 trường `HBĐ` & `CT`, stack theo số lượng
- **`src/modules/market_scanner.py`:** Gộp toàn bộ cảnh báo đồ ngon ở Hoán Bảo Đài (Lọc Đồ `0x81`) về duy nhất 1 khóa `mkt_good_hdb` (`🎯 HBĐ`) và toàn bộ cảnh báo Chợ Trời (Quét Icon Sạp `0x9B 0x00` + Quét Chi Tiết Sạp `0x9B 0x01`) về duy nhất 1 khóa `mkt_good_ct` (`🏪 CT`), truyền kèm đúng số lượng món mới (`count_inc`) và bỏ chi tiết từng món khỏi thông báo (chi tiết vẫn lưu đầy đủ trong danh sách `🎯 Kèo Lọc Đồ` tại tab `📈 Chợ`).
- **`src/log_panel.py`, `src/toast_manager.py`, `src/main.py`:**
  - `LogPanel.push_sticker_tag`: Hỗ trợ cộng dồn theo `count_inc`, hiển thị gọn tối đa 2 Sticker Tag `🎯 HBĐ (N)` và `🏪 CT (N)` (xóa tag sẽ tự reset bộ đếm về 0).
  - `ToastManager.show_toast`: Hỗ trợ `stack_key` cập nhật số lượng ngay tại chỗ trên cùng 1 thẻ Toast (`🎯 HBĐ · N đồ ngon` / `🏪 CT · N đồ ngon`) thay vì đẻ nhiều thẻ Toast tách lẻ, kèm giới hạn âm thanh `4s`/lần.
- **`tests/test_behaviors.py`:** Bổ sung `test_26_grouped_hdb_ct_good_item_alerts`.

---

## [v7.116] — 2026-12-29
### Trả lại spam nhặt 100% mọi đồ Boss + Mở lại Dash (khớp luật Thiên Lý Hành Vân 350px) + Giãn tầm Cận chiến ra `140px`
- **`src/modules/auto/farm.py`:** Gỡ bộ lọc bỏ đồ trong `_try_pickup_nearby_drops` để trả lại cơ chế spam nhặt **100% mọi vật phẩm rơi từ Boss** như trước.
- **`src/boss_patterns.py`:** Giãn vành đai **Cận chiến** (`melee` & `all_in`) từ `ideal_r = 88px` lên **`ideal_r = 140px`** (`min_r = 110px`, `max_r = 168px`, `stop_r = 185px`, `dash_min_r = 100px`, `dash_max_r = 190px`).
- **`src/modules/auto/boss_combat.py`:** Mở lại xả **Dash** chủ động cho `All-in` (vừa chạm 2 stack xả về 1 ngay) và `Cận chiến` kết hợp quỹ đạo tròn 1 chiều `140px` để tối ưu luật `350px`/lần của **Thiên Lý Hành Vân**.

---

## [v7.115] — 2026-12-29
### Thêm chế độ đánh Boss `Đứng im` (`stand_still`) — đứng im tại chỗ và xả skill
- **`src/modules/auto_helper.py`, `src/modules/auto/boss_combat.py`, `src/modules/auto/party_follow.py`:**
  - Thêm mục **`Đứng im`** (`stand_still`) vào dropdown kiểu đánh Boss cạnh `⚔ Boss`.
  - Khi ở chế độ **`Đứng im`** và có Boss trong tầm (`≤ 1400px` hoặc đang giao chiến), nhân vật giữ đứng yên hoàn toàn tại chỗ (nhả sạch WASD, không di chuyển/không né), bật tự đánh và tự động kích hoạt `_tick_skill_spammer` xả liên tục toàn bộ bảng skill (`1–6 + F2`).

---

## [v7.114] — 2026-12-29
### Khóa cứng Quét Thần Thức Tảo CHỈ chạy ở Khu 1
- **`src/modules/auto_helper.py`:** Thêm điều kiện bắt buộc `int(ch_tt.channel or 0) == 1` cho nhánh tự phát `Thần Thức Tảo` (`SEND 15 bd 05 00`) và cập nhật tooltip nút `Thần Thức`. Từ nay ở mọi khu khác Khu 1 (kể cả khi đang bật checkbox), tool tuyệt đối không bao giờ tự quét Thần Thức để tránh quét nhầm Linh Thú khi đang đánh Boss.

---

## [v7.113] — 2026-12-29
### Vá lỗi `AttributeError: 'GameSlotWidget' object has no attribute 'group_idx'` làm đứng Canh Chợ & Quét Linh Văn Đỏ
- **`src/modules/market_scanner.py`:** Thêm helper `_slot_to_key(sl)` tra cứu qua `self.context.get_groups()` (thay cho truy cập trực tiếp `sl.group_idx`/`sl.slot_idx` không tồn tại trên `GameSlotWidget`) ở `_tick_watch_scan`, `_send_hdb_0x80_bg` và `_tick_bazaar_icon_scan` → khôi phục 100% Canh Chợ, tự quét Linh Văn Đỏ (`sort=0x02`) và Quét Icon Sạp 20s.

---

## [v7.112] — 2026-12-29
### Vá lỗi nhận diện sai Sóng Nhẫn thường (`style=2`) & vùng đếm ngược dài (`dur=22s`) làm nhân vật đứng im khi đánh Boss
- **Phân tích từ `ws_Megumi_G1S1_20261229_134449.json` (`Thiên Niên Thụ Vương · Kim Đan`):**
  1. Nhánh `active_rings` (`style=2`) trong `src/modules/auto/boss_combat.py` không lọc theo chế độ `All-in` và gọi `release_all_move_keys()` mỗi khi nhân vật đứng ngoài `r1=200px` → khiến nhân vật đứng im `1,4–1,6s` liên tục mỗi đợt Sóng Nhẫn (đứt chuỗi 3s Thiên Lý Hành Vân).
  2. Vùng đếm ngược dài `zid=104` (`flag_safe=1, r1=260, dur=22.0s`) bị gán nhầm cờ `_is_lethal_ult=True` dù kéo dài 22 giây (không phải Tuyệt Sát).
- **`src/modules/auto/boss_combat.py`:**
  - Chế độ **`All-in`** bỏ qua hoàn toàn Sóng Nhẫn AoE thường (`flag_safe=0`, chỉ né khi `_is_lethal_ult=True`).
  - Cận chiến thường khi đứng ngoài `max_ring_r1` tiếp tục **chạy vòng tròn 1 chiều ngoài mép nhẫn** thay vì dừng đứng im.
  - Chỉ gán `_is_lethal_ult=True` cho vùng `flag_safe=1` có thời lượng thực `0.25s < dur <= 10.0s` (bỏ qua vùng trường tồn / sự kiện `> 10s`).

---

## [v7.111] — 2026-12-29
### Bộ Quét Icon Thảm Sạp Từ Xa (`20s`/lần · 9 hạng mục) + Vá sort Linh Văn Đỏ + Giữ nguyên màn hình xem Chợ khi Canh Chợ quét nền
- **`src/decoder/economy.py`:**
  - Nâng cấp `_parse_bazaar_0x9b` (`0x9B 0x00`) giữ lại đầy đủ mảng `icons` (tối đa 10 mini-icon trên thảm của mọi sạp trong Tứ Hải Phường Thị ngay từ xa, không cần mở sạp).
- **`src/modules/market_scanner.py` & `src/main.py`:**
  - **Quét Icon Thảm Sạp tự động (`👁 Quét Icon Sạp (20s)` + bảng `▾ Chọn loại` 9 hạng mục):** Tự quét mỗi 20s (và ngay khi có `0x9B 0x00` mới) khi **bất kỳ acc nào** đang đứng ở Chợ Trời (`map_id = 82`). **Bỏ qua 100% trang bị thường (`ef_gear_*`)**, phân loại 9 hạng mục (`🔴 Linh Văn Đỏ`, `🔥 Đồ Đỏ / TK`, `🥚 Trứng / Thú`, `💎 Tinh Hoa Th.`, `💠 Ấn Thượng`, `✨ Đá / Uyên`, `📜 Đạo Văn TK`, `🐉 NL Nguyên Anh`, `🔮 Pháp Bảo/Thảo`), chống spam theo từng `(sạp, chủ sạp, icon)` và đẩy thẳng vào `🎯 Kèo Lọc Đồ` + Sticker Tag.
  - **Vá lỗ hổng sót Linh Văn Đỏ giờ cao điểm:** Đổi `pkt_red` (`0x80 cat=0x08`) từ `sort = 0x00` sang **`sort = 0x02` (Mới đăng nhất)** để 100% Linh Văn Đỏ vừa treo luôn đứng đầu trang 1 (không bị trôi quá vị trí 20).
  - **Giữ nguyên hiện trạng màn hình Hoán Bảo Đài khi Canh Chợ quét nền:**
    - Ưu tiên chọn acc phụ **không đang mở HĐB** để chạy quét nền nếu có nhiều acc đang mở.
    - Ghi nhận mọi lệnh tìm kiếm `SEND 0x80 0x01` của chính người chơi (`record_user_hdb_0x80`), phân biệt với gói quét nền của tool (`_send_hdb_0x80_bg`), và **tự động phát lại đúng lệnh tìm kiếm cuối của người chơi** ngay sau khi quét nền xong → không còn bị nhảy mất màn hình đang lướt chợ mỗi 20s!
- **Kiểm thử:** Thêm `test_25_bazaar_icon_classifier_and_hdb_restore_0x80` (`25/25` PASS), `pyright` 0 lỗi, `deep_ui_clip_audit` 0 cắt chữ.

---

## [v7.110] — 2026-12-29
### Tối ưu hóa thao tác di chuyển đánh Boss theo luật mới của Linh Văn `Thiên Lý Hành Vân` (3s chạy liên tục)
- **`src/modules/auto/boss_combat.py`:**
  - **Quỹ đạo tròn 1 chiều mượt (`One-Way Smooth Orbit`) cho Cận chiến & All-in:** Gỡ bỏ đảo chiều zic-zac ngẫu nhiên `2.8–4.2s` (vốn hay rơi đúng mốc 3s gây *"lắc tại chỗ không tính"*), bổ sung quét trước tường KPM2 theo hướng tiếp tuyến để tự đổi chiều sớm trước khi đụng tường.
  - **Giữ nhịp chạy khi Boss `< 3% HP`:** Cận chiến & All-in tiếp tục lượn vòng nhẹ ở cự ly `85..115px` thay vì đứng im reset bộ đếm 3s.
  - **Bỏ spam Dash vì DPS trên cả 3 chế độ (`All-in`, `Cận chiến`, `Đánh xa`):** Vì Hành Vân bản mới đếm thời gian chạy 3s (không còn tích pixel), giữ trọn 2–3 stack Dash cho né Tuyệt Sát & AoE khẩn cấp.
  - **Bỏ lắc vi mô `±12..16px` trong lõi an toàn Tuyệt Sát:** Đứng vững gọn giữa vùng an toàn thay vì giật qua lại vô ích.

---

## [v7.109] — 2026-12-29
### Đập đi xây lại chức năng Tự đi Bí Cảnh (Máy trạng thái 7 Pha + Bản đồ phòng KPB1/KPB2 + 4 Mini-game + Khóa Rương 500 điểm)
- **Trích xuất bản đồ phòng Bí Cảnh (`src/knowledge_engine.py` → `memory/knowledge/dungeon_rooms.json`):**
  - Thêm `extract_dungeon_rooms_from_webdata()` & `load_dungeon_rooms()` giải mã trực tiếp định dạng nhị phân `KPB1`/`KPB2` trong `data.unity3d` cho toàn bộ **27 bản đồ Bí Cảnh** (`200..204`, `210..220`, `228..232`, `2181`, `2220..2224`; riêng Map 210 có 33 phòng).
- **Nâng cấp bộ giải mã `RECV 0x7F` & `0x51` (`src/decoder/events_0x7b.py`, `src/decoder/social_life.py`, `src/main.py`):**
  - `_parse_dungeon_state_0x7f()` đọc đầy đủ mảng `flags`, điểm `linh_khi` chính xác và tọa độ sống `fox_xy` của **Linh Hồ Dẫn Lộ** (`tail_vs[2]*4, tail_vs[3]*4`).
  - `_check_toast_51_flags()` nhận diện đủ **4 mini-game** (`Ngũ Hành Trận`, `Linh Hồ Dẫn Lộ`, `Ảo Trận Mê Lộ`, `Ký Ức Thạch Trận`), giới hạn mở 1 rương/người (`minigame_chest_limit`), tiến độ Trận Nhãn `cur/tot`, `tier_bao`, `boss_down`, `final_chest_opened`, `exited` và phát đủ danh sách `dungeon_events` không bị ghi đè trong cùng khung `0xDE`.
- **Viết mới toàn bộ `src/modules/auto/dungeon.py` (Máy trạng thái 7 Pha chuẩn thứ tự):**
  - **Chống kẹt tường 100% (`_dg_move_to`):** A* qua `NavGrid` + giám sát tiến độ 0.65s → ghi tường sống, lần 1 lách vuông góc 90°, lần 2 bỏ mục tiêu/phòng bị chặn sang phòng kế tiếp.
  - **Thứ tự chuẩn:** Nhặt đồ rơi từ Trận Nhãn/Rương → 4 Mini-game (bám tọa độ sống Linh Hồ, mở đúng 1 rương/trò tránh kẹt rương đồng đội) → Quái Tinh Anh → Quái thủ Trận Nhãn / Quái phòng → Quét từng phòng theo `KPB1`/`KPB2` (hết vòng mà chưa đủ 500 điểm thì tự reset chạy thêm 1 vòng farm quái) → Đủ 500 điểm mới quay lại hạ Boss → Mở Rương Cơ Duyên Bảo Phẩm (**Khóa cứng:** nếu Boss lỡ chết trước 500 điểm thì CẤM mở rương & né vùng rương cho tới khi đủ 500 điểm!).
  - **Giữ nguyên cơ chế vào trước / vào sau / Đội trưởng** và **đợi đúng 10 phút (`600s`)** sau khi mở Hòm Cuối rồi gửi `SEND 0x15 df 01 00` + `0x1E` tự thoát.
- **Kiểm thử:** Thêm `test_24_dungeon_7phase_500pt_lock_and_4minigames` vào `tests/test_behaviors.py` (`24/24` PASS).

---

## [v7.108] — 2026-12-28
### Thêm khung `💰 Đang đặt mua (Cao → Thấp)` trên Hoán Bảo Đài (tab `📈 Chợ`)
- **`src/modules/market_scanner.py`:**
  - Thêm mục **`💰 Đang đặt mua (Cao → Thấp)`** (kèm nút `🔄` quét ngay `0x73` & ô lọc tên nhanh): liệt kê toàn bộ các vật phẩm đang có người đặt mua (`bid_qty > 0`, `bid_price > 0`), sắp xếp giá đặt mua từ cao xuống thấp, đánh dấu màu theo mốc giá (`≥ 1M` vàng, `≥ 100K` xanh lá) và biểu tượng `🔥` cho món đang hết hàng bán.
  - Tự nạp sẵn từ `memory/market_cache.json` khi mới mở app và tự cập nhật mỗi lần quét Chợ.

---

## [v7.107] — 2026-12-28
### Vá lỗi Linh Văn Đỏ trong Watchlist có giá cao hơn giá trần bị nuốt im lặng (không báo ở nhóm `🔴 Linh Văn Đỏ`)
- **Phân tích từ `ws_Megumi_G1S1_20261228_224252.json`:** Viên **`Vạn Cổ Pháp Thân` (`#7714`, `lid=93074`)** treo **`8.000.000 LT`** vượt giá trần Watchlist (`6.000.000 LT`), nhưng nhánh Watchlist vẫn gán `matched_wl = True` khiến nhánh `🔴 Toàn bộ Linh Văn Đỏ` bên dưới bỏ qua không báo.
- **`src/modules/market_scanner.py`:** Chỉ gán `matched_wl = True` khi Watchlist thực sự khớp giá trần (`mp <= 0 or pr <= mp`). Khi giá vượt trần, vẫn **chặn tự mua 100%** nhưng cho rơi xuống nhánh `🔴 Linh Văn Đỏ` để báo đầy đủ lên `🎯 Kèo Lọc Đồ` & Sticker Tag.

---

## [v7.106] — 2026-12-28
### Vá lỗi Khai Khẩu không nhận diện 4 Khích Thượng Giới (`0x12..0x15`) + Giải mã trọn bộ 3 mini-game Bí Cảnh từ `RECV 0x7F`
- **Phân tích từ `ws_Megumi_G1S1_20261228_155050_p02.json`:** Huyết Hải Khích (`etype=0x13, eid=984, map=43`) gửi `ch_val=1` (từng bị giải mã thành Khu 2) nhưng mở & vào thẳng từ **Khu 1** (`15:48:23`), khiến Khai Khẩu ở Khu 1 bỏ qua toàn bộ 75 giây đếm ngược và lúc mở khe.
- **`src/decoder/events_0x7b.py`:** Đưa 4 Khích Thượng Giới (`0x12` Lôi Kiếp, `0x13` Huyết Hải, `0x14` Hư Thiên, `0x15` Vạn Yêu) về `ev_channel = 0` (Mọi khu) để Khai Khẩu hoạt động chính xác trên mọi khu.
- **Tư liệu giải mã 3 mini-game Bí Cảnh (`RECV 0x7F`, sẵn sàng cho đợt đập đi xây lại Bí Cảnh):**
  - `Ký Ức Thạch Trận` (Map 213): 6 ô đá 2×3 (`bytes[8..13]`), server chớp thứ tự `0x01` từng ô → dẫm theo đúng thứ tự (`0x0b/0x0c` → `0x03×6`).
  - `Ngũ Hành Trận` (Map 213): 5 cột ngũ giác (`bytes[16..20]`), dẫm theo vòng Ngũ Hành Tương Sinh (`4→3→0→1→2`), từng byte bật `0→1`.
  - `Linh Hồ Dẫn Lộ` (Map 214): 2 varint cuối `RECV 0x7F` stream trực tiếp tọa độ `(fox_x×4, fox_y×4)` mỗi 250ms → đi sát theo tọa độ hồ ly đến đích mở 2 rương cơ quan.

---

## [v7.105] — 2026-12-28
### Tích hợp chính thức Tự nhặt đồ Boss chọn lọc vào chế độ mặc định & gỡ bỏ nút Demo + nút `💰 Nhặt`
- **`src/modules/auto/farm.py` & `src/modules/auto/party_follow.py`:** Tích hợp `_is_boss_loot_allowed()` trực tiếp vào chế độ tự nhặt đồ Boss mặc định (cả acc chính lẫn thành viên theo Đội trưởng trong 12s sau khi hạ Boss): tự động bỏ qua Linh thạch (`6990`), Quặng bậc 1–9 (`5301..5309`), Luyện Tinh Sa (`8346`), Trang bị Trắng (`rarity=0`) & Xanh (`rarity=1`); giữ nguyên Trang bị Vàng/Hiếm (`rarity ≥ 2`) trở lên và mọi vật phẩm khác.
- **`src/modules/auto_helper.py`:** Gỡ bỏ hoàn toàn nút **`🎯 Nhặt đồ Boss (Demo)`** và nút **`💰 Nhặt`** trên từng thẻ nhân vật cho bảng điều khiển gọn gàng, sạch sẽ.

---

## [v7.104] — 2026-12-28
### Vá dứt điểm `AttributeError: 'GameSlotWidget' object has no attribute 'group_idx'` ở nút 1-Click `🔍 Tìm Chợ`
- **`src/modules/market_scanner.py`:** Sửa `_on_locate_selected_hit()` dùng trực tiếp `_find_buyer_slot()` (cho Hoán Bảo Đài) và duyệt `context.get_groups()` (cho Chợ Trời) thay vì truy cập `.group_idx`.
- **`tests/test_behaviors.py`:** Bổ sung kiểm chứng thực thi trực tiếp `_on_locate_selected_hit()` trong `test_22`.

---

## [v7.103] — 2026-12-28
### Thêm nút Demo `🎯 Nhặt đồ Boss (Demo)` tách biệt hoàn toàn với chế độ nhặt cũ
- **`src/decoder/economy.py`:** Nâng cấp `_parse_loot_drop_0x4e()` giữ lại chuỗi `meta` và giải mã phẩm chất `rarity` (`0=Trắng`, `1=Xanh`, `2=Vàng/Hiếm`, `3=Thượng`, `4=Cực phẩm`, `5=Đỏ Truyền Kỳ`) ngay khi đồ rơi xuống đất.
- **`src/modules/auto_helper.py` & `src/modules/auto/farm.py`:**
  - Thêm công tắc **`🎯 Nhặt đồ Boss (Demo)`** (mặc định TẮT, giữ nguyên 100% chế độ nhặt cũ khi tắt).
  - Khi BẬT: dừng toàn bộ kiểu nhặt khác, chỉ chạy khi hạ Boss và lọc bỏ **Linh thạch (`6990`)**, **Quặng bậc 1–9 (`5301..5309`)**, **Luyện Tinh Sa (`8346`)**, và **Trang bị Trắng (`rarity=0`) / Xanh (`rarity=1`)**; giữ nguyên **Trang bị Vàng/Hiếm (`rarity ≥ 2`) trở lên** và mọi nguyên liệu/vật phẩm khác.
- **`tests/test_behaviors.py`:** Thêm `test_23_boss_loot_demo_filter_0x4e` kiểm chứng trực tiếp trên gói `RECV 0x4E` thật từ `001048.json`.

---

## [v7.102] — 2026-12-28
### Bọc thanh cuộn dọc tổng cho mọi tab Sidebar + dọn bảng Chợ bị che + thêm `🛒 Lịch sử Tự mua / Bỏ lỡ`
- **`src/sidebar_widget.py`:** Bọc toàn bộ từng tab module trong `QScrollArea` dọc (`ScrollBarAsNeeded`, tắt cuộn ngang) — tab nào nhiều nội dung hơn chiều cao màn hình sẽ tự có thanh cuộn dọc tổng, chấm dứt việc dồn nén/che mất giao diện phía dưới.
- **`src/modules/market_scanner.py`:**
  - Xóa hẳn cụm `🔥 Cầu / 💰 Chênh / ⚡ Vol`, ô tìm kiếm và bảng giá bị che phía dưới (vẫn giữ nguyên đồng bộ giá nền `0x73` cho so giá Chợ Trời & Watchlist).
  - Thêm khung **`🛒 Lịch sử Tự mua / Bỏ lỡ`** (lưu bền 60 dòng gần nhất trong config, kèm nút `🧹` xóa): ghi rõ mọi lần gửi mua (`🛒`), mua thành công (`✅`), mua thất bại (`❌`), và cả các món quét được nhưng **không đủ Linh Thạch (`💸`)**, **chạm ngưỡng Giữ tối thiểu (`🛡`)**, hoặc **chưa mở acc mua / chưa đọc số dư LT (`⚠`)**.

---

## [v7.101] — 2026-12-28
### Vá lỗi `AttributeError: 'GameSlotWidget' object has no attribute 'slot_key'` khi bấm `🔍 Tìm Chợ`
- **`src/modules/market_scanner.py`:** Sửa `_on_locate_selected_hit()` dùng `f"G{sl.group_idx + 1}S{sl.slot_idx + 1}"` thay cho `sl.slot_key` ở cả nhánh Chợ Trời lẫn Hoán Bảo Đài.

---

## [v7.100] — 2026-12-28
### Chuyển thẻ trang bị dọc sang Hover Tooltip nổi + nâng cấp cuộn siêu mượt cho `🎯 Kèo Lọc Đồ`
- **`src/modules/market_scanner.py`:**
  - Gỡ khung `hits_detail` chiếm diện tích bên dưới; thay bằng **Rich-Text Hover Tooltip** trình bày trọn vẹn thẻ trang bị dọc (Gốc · 3 Cương · 3 Nhu · Phúc Duyên · Uyên Văn) ngay khi rê chuột vào bất kỳ món nào trong `🎯 Kèo Lọc Đồ`.
  - Thay `QListWidget` bằng `_SmoothHitsList` (`ScrollPerPixel`, ~1.2 dòng mỗi nấc lăn chuột thay vì nhảy vọt 3+ dòng), tăng chiều cao hiển thị (`128..176px`), thêm highlight dòng đang hover (`#1a2638`) để cuộn xem cực mượt và không bao giờ lạc món đang đọc.

---

## [v7.99] — 2026-12-28
### Phân biệt rõ Đồ Đỏ / Truyền Kỳ (`U...~B...`) với Đồ Thường (`B...`) & Linh Văn Đỏ (`U...~0.0.`) — bỏ qua Đồ Đỏ khi lọc C5
- **Xác thực từ capture `ws_Megumi_G1S1_20261228_115230.json`:**
  - `B...` = **Đồ Thường** (mục `cat=0x02`, Ấn/Linh Văn khảm nằm ở `segs[5]`).
  - `U<id>_0_6291456_0~B...` = **Đồ Đỏ / Truyền Kỳ** (mục `cat=0x04`, mặc định toàn bộ dòng đều là C5).
  - `U<id>_0_2097152_0_...~0.0.` = **Linh Văn Đỏ** (mục `cat=0x08`).
- **`src/gear_filter_engine.py`:** Gắn cờ `is_legendary=True` cho `U...~B...` (nhãn `Truyền Kỳ (Đỏ)` trên thẻ chi tiết) và mặc định **bỏ qua trong `evaluate_rule()`** để Đồ Đỏ không báo nhầm vào các bộ lọc Full C5 / nhiều dòng C5.
- **`src/modules/market_scanner.py`:**
  - Bỏ gói quét ngầm `cat=0x04` (tab Truyền Kỳ) — quét lọc đồ ngầm nay chỉ tốn **1 gói duy nhất (`cat=0x02, sort=0x02`)**.
  - Chặn `U...~B...` ở cả Bộ Lọc Đồ Hoán Bảo Đài (`0x81`), Bộ Lọc Đồ Chợ Trời (`0x9B`), lẫn nhánh báo Linh Văn Đỏ Chợ Trời (chỉ nhận `U...` không có `~B`).
- **`tests/test_behaviors.py`:** Bổ sung kiểm chứng Đồ Đỏ `U12_0_6291456_0~B239...` trong `test_22`.

---

## [v7.98] — 2026-12-28
### Thẻ chi tiết trang bị dọc chuẩn game (Gốc · 3 Cương · 3 Nhu · Phúc Duyên · Uyên Văn) + 1-Click `🔍 Tìm trên Chợ`
- **Giải mã đầy đủ từ capture `ws_Megumi_G1S1_20261228_115230.json`:**
  - Chuỗi trang bị `B...`: tách trọn vẹn `Gốc` (`segs[3]`), `Phúc Duyên` (`segs[4]`), `Tinh luyện +%` (`segs[6]`), `Uyên Văn` (`u<id>:<tier>:<val>`), Cường hóa & Phẩm chất (`~9.4`), và phân tách 6 dòng Linh Tính theo nhóm `LINH TÍNH · CƯƠNG` / `LINH TÍNH · NHU`.
  - Gói tìm kiếm Hoán Bảo Đài `SEND 0x80 0x01`: giải mã đủ trường tên món, bộ lọc nhiều dòng (`<aff_cnt>` + cặp zigzag `(affix_id, min_val)`), tab (`0x02` Trang bị / `0x04` Trang bị khảm Linh Văn / `0x08` Linh Văn Đỏ), và sắp xếp.
- **`src/gear_filter_engine.py`:** Nâng cấp `parse_full_gear()` và thêm `render_gear_card_html()` hiển thị thẻ chi tiết dọc y hệt giao diện game (badge `Gốc`, `C5/C4/C3`, `LINH TÍNH · CƯƠNG`, `LINH TÍNH · NHU`, `PHÚC DUYÊN`, `UYÊN VĂN 👁`).
- **`src/modules/market_scanner.py`:**
  - Bấm 1 lần vào bất kỳ dòng nào trong **`🎯 Kèo Lọc Đồ / Chợ Trời`** sẽ hiện ngay thẻ chi tiết trang bị theo chiều dọc ngay bên dưới.
  - Thêm nút **`🔍 Tìm trên Chợ`** (và bấm đúp vào dòng kèo):
    - **Hoán Bảo Đài:** 1-click gửi `SEND 0x80 0x01` lọc đúng **Tên món + 2 dòng chính bậc cao nhất + đúng tab**, bảng Hoán Bảo Đài trong game tự cập nhật ngay ra đúng 1–3 món khớp.
    - **Chợ Trời:** 1-click gửi `SEND 0x15` mở thẳng sạp chứa món đồ (khi đứng ở Map 82).
- **`tests/test_behaviors.py`:** Thêm `test_22_gear_card_and_hdb_locate_0x80` kiểm chứng parse/render thẻ dọc và gói `SEND 0x80 0x01`.

---

## [v7.97] — 2026-12-28
### Chặn triệt để lỗi sự kiện kênh khác kéo lệch điều khiển (`Nguyên Khí Triều` / `Uyên Khích` / `Liệt Phùng` / `Đoạt Xá`) + cách ly trạng thái per-slot
- **Phân tích từ chuỗi capture `ws_Megumi_G1S1_20261228_000553_p03.json` → `000834_p04.json` → `001048.json` & `diag_20261228.log`:**
  - Thủ phạm kéo Megumi, MintTea, CS11 xuyên bản đồ Hư Không Liệt Cốc ở **Khu 25** (`00:05:43–00:06:24`, từ `(5402,994)` → `(800,1440)`, đứng trong mây 0 điểm) là **Nguyên Khí Triều (`0x0D`, `eid=295`)** ở **Khu 1** (`ch_val=0, meta=""`) do quy tắc `_tg_multi_ch` (`v7.92`) ép `ev_channel=0` ngay cả khi `meta` rỗng.
  - Ngoài ra, `_uyen_khich`, `_nk_clouds`, `_liet_phung`, `_doat_xa` trước đây lưu chung theo `map_id` (không phân biệt `slot_key`), khiến acc đứng Khu 1 có `meta` thật (`ev_channel=0`) có thể rò sang kéo lệch điều khiển của acc khác đang ở cùng map nhưng khác khu.
- **`src/decoder/events_0x7b.py`:** Thay `_tg_multi_ch` bằng quy tắc **`_live_here_by_meta`**: chỉ coi `ev_channel = 0` khi `ch_val < 0` HOẶC server gửi kèm chuỗi `meta` không rỗng (`0x0C, 0x0D, 0x0E, 0x11, 0x16`); khi `meta == ""` khóa chặt về `ch_val + 1`.
- **`src/modules/auto/events.py`, `src/modules/auto_helper.py`, `src/main.py`:**
  - Chuyển toàn bộ `_nk_clouds`, `_uyen_khich`, `_liet_phung`, `_doat_xa` sang lưu riêng theo **`(slot_key, map_id)`** (đồng bộ với `_quy_khu_tide`), chấm dứt hoàn toàn việc rò trạng thái giữa các acc ở khác khu.
  - Siết khóa cho **Uyên Khích (`0x16`)**: chỉ cho phép tự di chuyển khi gói `0x7b` của chính acc đó có **`meta` không rỗng** (`r=...` / `c=...`), chặn 100% nhầm kênh kể cả khi đứng Khu 1.
- **`tests/test_behaviors.py`:** Nâng cấp `test_17` kiểm chứng trực tiếp trên capture `000553_p03.json` (`0x0D` `meta=""` → `channel=1`, Khu 25 không khớp) và kiểm chứng cách ly per-slot của Uyên Khích.

---

## [v7.96] — 2026-12-27
### Gỡ bỏ hoàn toàn Ground Click chuột ở Auto Farm Quái → 100% KPM2 NavGrid A* + WASD
- **`src/modules/auto/farm.py`:** Chuyển toàn bộ chế độ **Farm Quái** sang dùng **100% KPM2 NavGrid Weighted A* (`max_nodes=1400`) + WASD nền** thay vì `click_ground_offset_bg` — không bao giờ bấm nhầm UI/cổng/NPC, chạy mượt giống hệt nhau trên cả tab mở lẫn tab ẩn, tự nhả WASD khi vào bãi đông (≥ 3 quái đang đánh hoặc ≤ 210px) để Tự đánh (`H`) xả combo sạch sẽ.

---

## [v7.95] — 2026-12-27
### Thêm bảng Báo Sát Thương PvP nhận (`RECV 0x4D + 0x4B + 0x47`) ngay trong tab `🧭 Tiên Khư`
- **`src/packet_decoder.py`:** Giải mã trực tiếp đòn PvP đánh vào mình (`RECV 0x4D` → `pvp_hits`), chiêu người chơi khác tung (`RECV 0x4B` → `pvp_casts`), vũ khí/pháp bảo đang cầm (`RECV 0x47` → `pvp_player_gear`), và sự kiện tử vong thành Khư Hồn (`RECV 0x51` → `tien_khu_death`).
- **`src/modules/tien_khu_compass.py` & `src/main.py`:** Thêm khung **`⚔ Sát thương PvP nhận`** (kèm nút `🧹` xóa) ngay trong tab `🧭 Tiên Khư` — tự gom từng đợt sát thương theo kẻ tấn công (`PID`, vũ khí, số hit, tổng dmg, max hit, tên chiêu từ `wiki_official.json`) và in dòng **`💀 TỬ VONG`** nổi bật kèm đòn kết liễu khi thành Khư Hồn.

---

## [v7.94] — 2026-12-27
### Vá lỗi gói delta 1-sạp `0x9B 0x00` ghi đè danh sách Chợ Trời & spam log + hỗ trợ đồ `U...~B...` trên Chợ Trời
- **`src/modules/market_scanner.py`:**
  - Phân biệt gói `0x9B 0x00` đầy đủ (`>= 5` sạp khi vừa vào Map 82) với gói cập nhật delta (`1..4` sạp khi có sạp bán/thêm đồ): gói delta nay **merge** vào `_bazaar_stalls` và chỉ reset cache quét của đúng `stall_id` vừa đổi, chấm dứt việc ghi đè mất 19 sạp còn lại và spam log `"1/1 sạp có hàng"`.
  - Mở rộng Bộ Lọc Đồ Chợ Trời hỗ trợ cả trang bị khảm Linh Văn (`U...~B...`) đồng bộ với Hoán Bảo Đài.

---

## [v7.93] — 2026-12-27
### Vá lỗi ngầm Uyên Khích (`0x16`) không tự chạy ở các Khu khác Khu 1 (Khu 5, Khu 25...)
- **Phát hiện từ capture `ws_Megumi_G1S1_20261227_194245.json` (so sánh với `145917`):**
  - Server **luôn gửi `ch_val = 0`** cho Uyên Khích (`0x16`) trên **mọi khu** (Khu 25 gửi `eid=1353, ch_val=0`, đổi sang Khu 5 server lập tức tráo sang `eid=1352, ch_val=0`).
  - Dấu hiệu phân biệt thật giữa **đúng khu** và **sai khu/map khác** là chuỗi `meta`: khi **đúng khu đang đứng**, server stream đầy đủ `meta` (`r=62.81.1|42.71.1|43.88.1;g=1;p=78`); khi **sai khu**, `meta` rỗng (`""`).
- **`src/decoder/events_0x7b.py`:** Với `etype == 0x16`, khi có `meta` thì `ev_channel = 0` (tự chạy Pha 1/2/3 trên mọi khu khi tắt Farm, vẫn giữ nguyên luật bỏ qua nếu đang bật Farm ở khu > 1); khi `meta` rỗng vẫn khóa `ch_val + 1` để chống chạy nhầm `phase=1` sai khu.
- **`tests/test_behaviors.py`:** Cập nhật `test_05` kiểm chứng cả 2 nhánh có/không có `meta` của Uyên Khích.

---

## [v7.92] — 2026-12-27
### Vá triệt để lỗi nhận nhầm `Khu 3` ở Hư Không Liệt Phùng & các sự kiện Thượng Giới đa khu (`0x0C..0x11`)
- **Chứng minh từ capture `ws_Megumi_G1S1_20261227_191711.json`:** Megumi đang ở **`Hư Không Liệt Cốc · Khu 1`** (`0x68: channel=1`) và đang đóng khe & nhận quà Hư Không Liệt Phùng (`kills=9, sec_in_ring=48, +1 Luyện Tinh Sa`), nhưng `RECV 0x7b` gửi `ch_val = 2` (số lượng/phạm vi đa khu, không phải chỉ riêng Khu 3) khiến bộ lọc kênh `v7.73` nhận nhầm là `Khu 3` và bỏ qua sự kiện!
- **`src/decoder/events_0x7b.py`:** Coi 5 sự kiện Thượng Giới mở đa khu (`0x0C` Hư Không Liệt Phùng, `0x0D` Nguyên Khí Triều, `0x0F` Linh Thú Xuất Thế, `0x10` Đoạt Xá Tà Tu, `0x11` Quy Khư Triều Tịch) là `ev_channel = 0` (**Mọi khu**), đồng thời giữ nguyên khóa khớp 1-khu chặt chẽ (`ch_val + 1`) cho **Khai Khẩu (`0x01`, `0x1A..0x1D`)**, **Uyên Khích (`0x16`)**, và **Lôi Vân (`0x09`)**.
- **`tests/test_behaviors.py`:** Cập nhật `test_05` kiểm chứng tách biệt chuẩn 2 nhóm trên.

---

## [v7.91] — 2026-12-27
### Vá lỗi báo nhầm `🎉 Hoàn thành sự kiện` sớm & sai Khu ở Hư Không Liệt Phùng (`0x0C`)
- **`src/decoder/events_0x7b.py`:** Không kích hoạt hoàn thành Hư Không Liệt Phùng từ chuỗi `"đã đóng"` khi vẫn còn khe chưa đóng (`"Ổn định khe: đã đóng · 98% · 59%"`); gắn kèm trường `channel` vào `map_event_completed` và `active_map_events_0x7b`.
- **`src/main.py`:** Lọc theo đúng `cur_channel` trong `_handle_map_event_completion` để không báo hoàn thành sự kiện diễn ra ở Khu khác.

---

## [v7.90] — 2026-12-27
### Nâng cấp kiến trúc cấp hệ thống: Pyright Static Type Checker (`[6/6]`) + Luồng nền `ComputeWorker` cho Fishing CV & NavGrid A*
- **1. Static Type Checker (`pyrightconfig.json` + `tests/audit_suite.py` `[6/6]`):**
  - Cài đặt `pyright 1.1.414` vào `.venv`, cấu hình `pyrightconfig.json` kiểm tra toàn bộ `src/` và tích hợp trực tiếp vào `tests/audit_suite.py` bước `[6/6]`.
  - Phát hiện & vá ngay **4 lỗi tĩnh thật** ngay lần chạy đầu tiên:
    - `src/decoder/social_life.py:83`: lỗi `NameError` (`PacketDecoder._solve_tan_van_riddle` → `SocialLifeMixin._solve_tan_van_riddle`).
    - `src/packet_decoder.py`: chuẩn hóa kiểu trả về `process_packet -> Dict[str, Any]` (xóa sạch 14 cảnh báo ở `main.py`).
    - `src/modules/auto/farm.py:422`: `QMenu(btn)` thay vì `QMenu(self)`.
    - `src/modules/fishing_helper.py:65`: `img.save(fpath)` chuẩn PySide6.
- **2. Luồng nền `ComputeWorker` (`src/compute_worker.py` — mới, 121 dòng):**
  - `ThreadPoolExecutor(max_workers=2)` kèm cơ chế **chống dồn hàng đợi (`submit_coalesced`)** theo khóa `(scope, task_key)` và cầu nối Qt `Signal` trả kết quả an toàn về Main Thread; tự đóng sạch khi tắt app (`src/main.py` `closeEvent`).
  - **`src/modules/fishing_helper.py`:** Tách toàn bộ phép tính pixel CV của cả 4 mini-game (`Linh Hoàn`, `Thủy Tiễn`, `Ngư Ảnh`, `Linh Đang`) sang `ComputeWorker` → giữ UI Main Thread mượt 100%.
  - **`src/nav_grid.py`:** Bảo vệ `_path_cache` bằng `threading.RLock()` và bổ sung `prefetch_path_async()` chạy Weighted A* trên luồng nền không chặn UI.
- **`tests/test_behaviors.py`:** Bổ sung bài test **#21** (`test_21_compute_worker_coalescing_and_nav_prefetch`).

---

## [v7.89] — 2026-12-27
### Thay nút `🧪 Test Tag` thành `🧹 Xóa Tag` + Bổ sung đầy đủ thông báo trước & Sticker Tag cho Tử Tiêu Tinh Long
- **`src/log_panel.py`:** Thay nút `🧪 Test Tag` thành nút **`🧹 Xóa Tag`** (`clear_all_sticker_tags()`) để xóa toàn bộ Sticker Tag cùng lúc chỉ bằng 1 click.
- **`src/decoder/models.py`, `src/decoder/social_life.py`, `src/decoder/boss_combat.py`, `src/modules/boss_radar.py`:**
  - Bổ sung từ khóa `tu_tieu` / `tử tiêu` / `thanh_tieu` / `linh_long` vào `_NOTICE_BOSS_KEYS`, giữ nguyên tên chính xác **`Tử Tiêu Tinh Long`** (không còn bị gộp mất chữ `"Tử Tiêu"` thành `"Tinh Long (Lang thang)"` làm mất Sticker Tag `🐉 Tử Tiêu`!).
  - Bắt dự phòng thông báo trước (`upcoming`) & xuất hiện qua cả `RECV 0x5D` lẫn `RECV 0x5A`, đồng thời kích nhấp nháy đồng hồ báo động (`boss_alert_triggered`) khi Boss Lang Thang lớn sắp xuất hiện.

---

## [v7.88] — 2026-12-27
### Tùy chỉnh ngưỡng báo Kèo Hời Chợ Trời (`🏪 Sạp ≥` LT & `Rẻ ≥` %)
- **`src/modules/market_scanner.py`:**
  - Thêm hàng cấu hình **`🏪 Sạp ≥: [200000] Rẻ ≥ [25]%`** ngay trong tab `📈 Chợ` (lưu bền vào config `bazaar_min_hdb_price` & `bazaar_min_disc_pct`, nhập `0` để tắt riêng báo kèo rẻ).
  - Nâng ngưỡng mặc định từ `10.000 LT / -15%` lên **`200.000 LT / -25%`** so với giá Hoán Bảo Đài, loại bỏ triệt để spam các món rác giá rẻ.

---

## [v7.87] — 2026-12-27
### Vá lỗi trùng tên hàm cũ ghi đè bộ giải Mini-Game mới + sửa báo nhầm `THẮNG` khi hết giờ
- **Nguyên nhân gốc (từ `memory/logs/diag_20261227.log`):**
  - Trong `src/modules/fishing_helper.py` vẫn còn 3 hàm cũ cùng tên (`analyze_ngu_anh_roi`, `analyze_thuy_tien_roi`, `analyze_linh_hoan_roi` ở dòng 509/666/776) ghi đè lên các hàm vừa import từ `fishing_mg_solver.py`, gây `AttributeError`/`TypeError` ở mọi tick nên cả 3 mini-game không tự bấm.
  - Khi mini-game hết giờ, game gửi `SEND 15 9e 02 03 ... 00` (`count=0`) và server vẫn trả `RECV 0x62 9e 01 01` nên `fishing_mg_recorder` gắn nhầm nhãn `THẮNG`.
- **Đã sửa:**
  - **`src/modules/fishing_helper.py`:** Gọi trực tiếp qua namespace `_mg_cv.analyze_*` từ `modules.fishing_mg_solver`, triệt tiêu 100% khả năng bị ghi đè tên hàm.
  - **`src/modules/fishing_mg_recorder.py`:** Kiểm tra gói `SEND 15 9e 02` trước khi chốt nhãn — nếu `count=0` (`159e0203...00`) sẽ gắn đúng nhãn `HỤT` (`fail`) thay vì `THẮNG`.

---

## [v7.86] — 2026-12-27
### Tự Chơi Nền Cả 3 Mini-Game Câu Cá Mới (`🎮 Tự MG (Hoàn/Tiễn/Ảnh)`) — Kiểm Chuẩn Offline 100%
- **`src/modules/fishing_mg_solver.py`** *(mới, 252 dòng, thuần `PySide6 QImage`, 0 phụ thuộc ngoài)*:
  - **🎯 Linh Hoàn (`mg_type & 1`):** Đo góc tròn của cung xanh lá & kim vàng quanh tâm đồng hồ (kèm bộ nhớ `prev_arc` giữ cung hẹp ở vòng 3 khi kim đè lên) → bấm `Space` nền đúng lúc (`3/3` khớp thao tác thật).
  - **🏹 Thủy Tiễn (`mg_type & 2`):** Tách cụm mũi tên sáng trắng ngoài cùng bên phải (ô đang chờ bấm) và phân loại 4 hướng (`up/down/left/right`) bằng độ trải đầu mũi tên (`11/11 = 100%` khớp đáp án `SEND 15 9e`).
  - **🐟 Ngư Ảnh (`mg_type & 4`):** Xác thực nền nước xanh đậm + tìm tâm cụm bóng cá đen tuyền → click chuột nền `click_canvas_frac_bg` kèm rung tay tự nhiên `±0.4%` (`100%` trúng tâm bóng cá).
- **`src/modules/fishing_helper.py`:**
  - Thêm công tắc **`🎮 Tự MG (Hoàn/Tiễn/Ảnh)`** (mặc định bật) ngay dưới `🔔 Tự Linh Đang`.
  - Hỗ trợ cả mini-game đơn lẫn **chuỗi combo** (vd `Thủy Tiễn → Linh Đang`); khi mọi mini-game trong đợt đều đã có bộ tự chơi bật sẽ xử lý hoàn toàn trong nền **không cướp màn hình chính**.
- **`tests/test_behaviors.py`:** Bổ sung bài test **#20** (`test_20_fishing_mg_cv_solvers_synthetic`).

---

## [v7.85] — 2026-12-27
### Quét nền Trang Bị Mới Nhất trên Hoán Bảo Đài (`sort=0x02`) + Chống Boom Notification + Fix đồ `U...~B...` & tiền `Tiên Thạch`
- **Giải mã đầy đủ byte `SORT` (byte 12) & `CAT` (byte 15) của `SEND 0x80` từ `ws_Megumi_G1S1_20261227_164150.json`:**
  - `SORT`: `0x00` = Giá tăng dần, `0x01` = Giá giảm dần, `0x02` = **Mới đăng nhất** (`listing_id` giảm dần), `0x03` = Cấp/Phẩm cao nhất.
  - `CAT`: `0x02` = Trang bị, `0x04` = Trang bị khảm Linh Văn (`U...~B...`), `0x08` = Linh Văn Đỏ.
- **`src/modules/market_scanner.py`:**
  - Tự động quét nền siêu nhẹ (chỉ 2 gói/chu kỳ ~25s) khi bật `🔔 Canh Chợ` và có quy tắc `🎯 Lọc Đồ` đang bật: 20 trang bị **mới đăng nhất** (`cat=0x02, sort=0x02, page=0`) + toàn bộ trang bị khảm Linh Văn (`cat=0x04, page=0`).
  - **Chống Boom Notification khi lướt Hoán Bảo Đài:** Gom tối đa **1 Toast tóm tắt duy nhất** cho cả trang `0x81` + **cooldown Toast 10 giây** (vẫn ghi đầy đủ 100% từng món khớp vào khung `🎯 Kèo Lọc Đồ / Chợ Trời` để soi lại).
- **`src/gear_filter_engine.py`:** Nâng cấp `parse_full_gear` đọc được cả trang bị đã khảm Linh Văn (`U...~B...`).
- **`src/decoder/economy.py`:** Sửa lỗi zigzag-decode nhầm byte `flag` (`u8`) trong `_parse_stall_listings_0x81` khiến tiền **Tiên Thạch (`0x01`)** trước đây hiện thành `UNKNOWN` thay vì `TT`.
- **`tests/test_behaviors.py`:** Mở rộng bài test `#19` kiểm chứng `U...~B...`, gom 1 Toast/đợt & cooldown 10s.

---

## [v7.84] — 2026-12-27
### Vá triệt để lỗi `NameError` làm tê liệt Đánh Boss (chỉ còn né tuyệt sát) + nâng cấp AST NameError Scanner
- **Nguyên nhân gốc (xác nhận từ `memory/logs/diag_20261227.log` & capture `ws_Megumi_G1S1_20261227_160327.json`):**
  - Sau đợt tách mixin GĐ 3B/3C, `_tick_loot_slot` ([farm.py](file:///c:/Users/Tu%20Mai/Downloads/Project%20Tu%20tien/src/modules/auto/farm.py#L870)) thiếu tham số `following_now` → ném `NameError: name 'following_now' is not defined` ở mọi tick ngay sau pha né tuyệt sát, làm `_tick_boss_and_loot_movement` ngắt trước khi kịp gọi `_tick_boss_combat_slot` và `_tick_farm_slot`.
- **Quét AST toàn bộ `src/**/*.py` & vá sạch cả 12 `NameError` tiềm ẩn còn sót lại:**
  - `src/modules/auto/farm.py`: thêm `following_now`, `in_boss_zone`, `in_boss_kill_walk` cho `_tick_loot_slot` / `_tick_farm_slot`; bổ sung import `diag_log`, `_ITEM_ID_TO_NAME`.
  - `src/modules/auto/events.py`: thêm `in_boss_zone`, `want_loot` cho `_tick_events_slot`; bổ sung import `diag_log`.
  - `src/modules/auto/boss_combat.py`: bổ sung import `UYEN_BOSS_TYPES` (`boss_catalog`) và `get_weapon_combat_band` (`boss_patterns`).
  - `src/modules/auto/party_follow.py`: bổ sung import `QInputDialog`.
  - `src/main.py`: bổ sung import `log_suppressed`.
  - `src/modules/auto_helper.py`: truyền đủ tham số xuống `_tick_events_slot`, `_tick_loot_slot`, `_tick_farm_slot`.
- **`tests/audit_suite.py`:** Nâng cấp bước `[2/5]` quét AST toàn diện cả `self._*` lẫn **mọi biến/import chưa khai báo (`NameError`)** trên toàn bộ `src/**/*.py` → chặn vĩnh viễn lỗi tương tự trong tương lai.

---

## [v7.83] — 2026-12-27
### Sửa triệt để lỗi chồng UI Bộ Lọc Trang Bị + Vá 7 lỗi nghiêm trọng ở Tự Mua & Canh Chợ
- **Bộ Lọc Trang Bị (`src/gear_filter_dialog.py`):**
  - Sửa `_clear_layout` ẩn và gỡ parent (`w.hide(); w.setParent(None)`) trước `deleteLater()` + dọn đệ quy layout con — chấm dứt lỗi card nhóm điều kiện cũ vẽ đè lên card mới khi chuyển bộ lọc hoặc thêm/xóa nhóm.
  - Tách hàng `Số dòng (Min/Max)` và hàng `Số dòng C5 ≥ / Full C5` thành 2 hàng độc lập; đặt `AdjustToMinimumContentsLengthWithIcon` cho `cmb_aff`, tăng kích thước hộp thoại (`960×620`, min `860×520`) và nới nút `✕` (`28px`) -> **0 chồng UI, 0 cắt chữ**.
- **Tự Mua Linh Văn Đỏ (`src/modules/market_scanner.py`):**
  - Chặn tự mua khi `auto_buy_keep_lt > 0` mà chưa đồng bộ số dư Linh Thạch (`cur_lt is None`) thay vì bỏ qua kiểm tra.
  - Chuyển `_pending_buy` sang hàng đợi FIFO theo `slot_key` (có timeout 15s) và trừ tạm `pending_reserved` trong cùng 1 gói `0x81` -> chống mua liên tiếp 2 món vượt ngưỡng `Giữ LT` hoặc ghi đè theo dõi ACK.
  - Chặn gửi lệnh mua nếu `cur_lt - pending_reserved < price`; ưu tiên chọn acc đang mở & tự lưu cấu hình khi khởi tạo dropdown `Acc mua`.
- **Canh Chợ & Lọc Đồ & Chợ Trời (`src/modules/market_scanner.py`):**
  - **Vá lỗi chí mạng làm giá tham chiếu Hoán Bảo Đài (`_price_by_id`) luôn bằng 0:** `update_market_summary` dùng sai key `it.get("id")` thay vì `it.get("item_id")`, và `_load_cached_market_prices` đọc sai key `data.get("items")` thay vì `data.get("prices")` -> khôi phục 100% chức năng so sánh Chợ Trời rẻ hơn HĐB ≥ 15% và Nổ Hũ động!
  - Vá lỗ hổng Bộ Lọc Đồ trên Hoán Bảo Đài (`0x81`) khi món treo bán bằng **Tiên Thạch** (`flag > 0`): không còn truyền `price = 0` làm vượt qua giá trần Linh Thạch (`max_price > 0`).
- **Kiểm thử (`tests/test_behaviors.py`):** Sửa `test_11` dùng đúng schema `stats/affix_id` và thêm bài test **#19** (`test_19_market_autobuy_safety_and_prices`).

---

## [v7.82] — 2026-12-27
### Bộ Tự Ghi Học 4 Lớp cho Mini-Game Câu Cá (`🎓 Tự học MG` — Mũi tên, Bóng cá, Đồng hồ quay...)
- **`src/modules/fishing_mg_recorder.py`** *(mới, 265 dòng)*:
  - Tự động kích hoạt ngay khi `RECV 0x5E` báo `mg_type > 0` (chạy cả khi câu tay lẫn khi bật auto câu) và tự dừng + đóng gói khi có `challenge_done` / `caught` / `missed`.
  - Ghi đồng bộ **4 lớp dữ liệu chung mốc `t_ms`** vào `memory/fishing_learn/mg<type>_<time>_<slot>_<win|fail>/`:
    1. **Ảnh màn hình (`frames/*.jpg`)**: chụp định kỳ **10 FPS** (`<= 960px`, JPEG Q82) **+ chụp thêm 1 ảnh tức thời ngay khoảnh khắc bấm phím (`keydown`) hoặc click chuột (`pointerdown`)** để bắt chính xác góc kim đồng hồ / hướng mũi tên / bóng cá.
    2. **Thao tác tay (`inputs`)**: phím bấm (`code`, `key`) và tọa độ chuột chuẩn hóa `0..1` (`nx`, `ny`, `btn`).
    3. **Gói tin WebSocket (`ws_packets`)**: toàn bộ `SEND/RECV` (`<= 2048B`) phát sinh trong suốt mini-game.
    4. **Kết quả (`outcome`)**: tự gắn nhãn `win` / `fail` & tự xoay vòng giữ tối đa 20 phiên mới nhất.
- **`src/ws_hook.py` & `src/game_slot_widget.py`:** Thêm hook JS `window.__tutienMgLearnOn` (0% tải khi không ghi) và tín hiệu `mg_input_event`.
- **`src/modules/fishing_helper.py` & `src/main.py`:** Thêm công tắc **`🎓 Tự học MG (Ảnh+Phím+WS)`** (mặc định bật) trên tab `🎣 Câu`, tự móc luồng WS & thao tác tay.
- **`tests/test_behaviors.py`:** Bổ sung bài test **#18** (`test_18_fishing_mg_recorder_4layer_session`).

---

## [v7.81] — 2026-12-27
### Khóa chặt khớp Khu cho Uyên Khích (`0x16`) + thêm bài test hành vi #17 chống chạy nhầm khu
- **Phát hiện từ `ws_Megumi_G1S1_20261227_145917.json`:** Megumi đang đứng ở **Map 5 (`Kim Sa Hạp Cốc`), Khu 2**, trong khi Uyên Khích (`0x16`) trên Map 5 gửi `ch_val = 0` (**chỉ Khu 1**).
- **`src/decoder/events_0x7b.py`:** Bỏ ngoại lệ `or etype == 0x16` — thống nhất 100% quy tắc server cho mọi sự kiện (`ch_val < 0 -> 0 Mọi khu`, `ch_val >= 0 -> ch_val + 1`).
- **`src/modules/auto/events.py`:** Siết chặt `ch_ok` của Uyên Khích thành `(uk_ch <= 0) or (ch_lv.channel > 0 and uk_ch == ch_lv.channel)` (không cho phép Khu 2 hoặc chưa rõ khu chạy nhầm vào Uyên Khích Khu 1).
- **`tests/test_behaviors.py`:** Cập nhật `test_05` & bổ sung **`test_17_uyen_khich_channel_strict_no_cross_channel`** chạy lại trực tiếp gói `145917` (tổng cộng **17/17 Behavioral Unit Tests**).

---

## [v7.80] — 2026-12-27
### Đại Tái Cấu Trúc — Giai Đoạn 4 (Hoàn Tất): Xóa 90 silent `except Exception: pass` & Chuẩn hóa Atomic Storage
- **Observability (Xóa nuốt lỗi thầm lặng):** Thay thế toàn bộ **90/90** khối `except Exception: pass` trong luồng nghiệp vụ trên **23 file** (`game_slot_widget.py`, `main.py`, `market_scanner.py`, `knowledge_engine.py`, `reforge_helper.py`, `ws_inspector.py`, `decoder/*`, `modules/auto/*`, ...) bằng **`log_suppressed(tag, exc)`** (chống flood 60s/cặp lỗi, ghi thẳng vào `diag_YYYYMMDD.log`).
- **Atomic Storage:** Chuẩn hóa lưu/đọc `alchemy_cache.json` (`src/main.py`) và `farm_routes.json` (`src/modules/auto/farm.py`) sang `safe_load_json` / `atomic_save_json` (`src/storage.py`).
- **Tổng kết Đại Công Trình (`v7.74 → v7.80`):**
  - `auto_helper.py`: **10.487 → 2.414 dòng** (-77%, tách thành 7 controller chuyên biệt dưới `src/modules/auto/`).
  - `packet_decoder.py`: **4.011 → 809 dòng** (-80%, tách thành 6 module dưới `src/decoder/`).
  - `silent except: pass` nghiệp vụ: **90 → 0**.
  - Kiểm thử tự động: **5/5 tầng PASS** (`52/52 file`, `0` thuộc tính thiếu, `16/16 Behavioral Unit Tests`, `0` lỗi cắt chữ trên 8 tab).

---

## [v7.79] — 2026-12-27
### Đại Tái Cấu Trúc — Giai Đoạn 3C: Tách `Farm / Chạy Bãi / Nhặt Đồ` & `Tổ Đội / Theo ĐT / Hồi Sinh` khỏi `auto_helper.py` (-3.135 dòng!)
- Hoàn thiện bộ 7 controller chuyên biệt dưới **`src/modules/auto/`**:
  - `src/modules/auto/farm.py` (1.557 dòng — `FarmMixin`): toàn bộ quản lý tuyến Chạy Bãi, `✨ Auto Vẽ KPM2` (BFS + 2-opt), Farm Quái, Nhặt đồ & lọc Pet (`_tick_loot_slot`, `_tick_farm_slot`).
  - `src/modules/auto/party_follow.py` (1.799 dòng — `PartyFollowMixin`): toàn bộ Tổ đội, Triệu hồi, Theo Đội Trưởng, Hồi sinh, 2-hop Travel, Watchdog & Xả Skill.
- **`src/modules/auto_helper.py`** rút gọn từ **10.487 → 2.414 dòng** (-77% kích thước!), và hàm điều phối `_tick_boss_and_loot_movement` rút từ **3.436 → ~220 dòng** thành bảng thứ tự ưu tiên rõ ràng.
- **Kiểm chứng:** `tests/audit_suite.py` **52/52 file, 16/16 Behavioral Tests, 0 lỗi**, `deep_ui_clip_audit.py` **0 lỗi cắt chữ trên 8 tab**.

---

## [v7.78] — 2026-12-27
### Đại Tái Cấu Trúc — Giai Đoạn 3B: Tách Chiến Đấu Boss & Toàn Bộ 8 Sự Kiện khỏi `auto_helper.py` (-4.142 dòng!)
- Tạo thêm 2 controller chuyên biệt dưới `src/modules/auto/`:
  - `src/modules/auto/boss_combat.py` (2.181 dòng — `AutoBossCombatMixin`): toàn bộ quản lý Boss realtime, Né Tuyệt Sát (`0x59`), Né đa chiêu 12 hướng, All-in Dash `1↔2` stack, Cận chiến / Đánh xa Kiting, trả thưởng & tele tổ đội săn Boss (`_tick_boss_dodge_slot`, `_tick_boss_combat_slot`).
  - `src/modules/auto/events.py` (2.134 dòng — `EventsMixin`): toàn bộ 8 sự kiện bản đồ (Uyên Khích, Hư Không Liệt Phùng, Nguyên Khí Triều, Lôi Vân Tụ Đỉnh, Quy Khư Triều Tịch, Đoạt Xá Tà Tu, Bia Truyền Thừa, Bắt Linh Thú & Rương Uyên — `_tick_events_slot`).
- **`src/modules/auto_helper.py`** giảm mạnh từ **9.691 → 5.549 dòng** (đã cắt gần 50% từ mốc gốc 10.487 dòng!).

---

## [v7.77] — 2026-12-27
### Đại Tái Cấu Trúc — Giai Đoạn 3A: Tách `Desync Engine`, `Khai Khẩu` & `Bí Cảnh` khỏi `auto_helper.py` vào `src/modules/auto/`
- Tạo gói **`src/modules/auto/`** gồm 3 controller chuyên biệt đầu tiên:
  - `src/modules/auto/desync.py` (141 dòng): Toàn bộ Centralized Desync Engine (`DesyncMixin`).
  - `src/modules/auto/khai_khau.py` (416 dòng): Toàn bộ Khai Khẩu + Turbo Burst 35ms + `_tick_khai_khau_slot` (`KhaiKhauMixin`).
  - `src/modules/auto/dungeon.py` (309 dòng): Toàn bộ `🏰 Bí cảnh` 4-Hướng Chính Tremaux + `_tick_dungeon_slot` (`DungeonMixin`).
- **`src/modules/auto_helper.py`** rút gọn từ **10.487 → 9.691 dòng** (-796 dòng) và tách sạch 2 khối tick nội tuyến ra khỏi `_tick_boss_and_loot_movement`.
- **`tests/audit_suite.py`:** Bổ sung phân giải thuộc tính host cho `*Mixin` để kiểm tra AST vẫn bắt 100% lỗi gõ nhầm tên thuộc tính bên trong Mixin.

---

## [v7.76] — 2026-12-27
### Đại Tái Cấu Trúc — Giai Đoạn 2: Tách `packet_decoder.py` (4.011 dòng → 6 module gọn dưới `src/decoder/` + facade 809 dòng)
- Tạo gói **`src/decoder/`** tách rõ trách nhiệm từng miền giải mã giao thức:
  - `src/decoder/binary.py` (57 dòng): ZigZag/Varint & bung gói gộp `0xDE`.
  - `src/decoder/models.py` (496 dòng): Dataclass (`CharacterState`, `LiveBossState`, `BossRealtimeEvent`, `LootDropEvent`), danh mục vật phẩm, tính Tu Vi/Căn Cơ & regex dùng chung.
  - `src/decoder/events_0x7b.py` (629 dòng): Sự kiện thế giới `0x7B`, Bí Cảnh `0x7F`, tia sét `0x61`.
  - `src/decoder/boss_combat.py` (700 dòng): Boss thế giới `0x58`, vùng AoE `0x59`, thông báo `0x5A`, thực thể `0x46`, spawn `0x49`.
  - `src/decoder/economy.py` (376 dòng): Đồ rơi `0x4E`, túi đặc sản `0xCF/0xCE`, Hoán Bảo Đài `0x73/0x81`, Chợ Trời `0x9B`.
  - `src/decoder/social_life.py` (1.171 dòng): Toast `0x51`, giải đố Tàn Văn, Động Phủ `0xA3`, Tổ đội `0x68`, Câu cá/Tử vong `0x5E`, Hái thuốc `0x82`, Tiên Khư `0x97`, Thần Thức `0xF5`.
- **`src/packet_decoder.py`** rút gọn từ **4.011 → 809 dòng** (Facade + dispatcher `process_packet`), giữ 100% tương thích ngược mọi import cũ.
- **`tests/audit_suite.py`:** Nâng cấp kiểm tra AST `[2/5]` nhận diện kế thừa Mixin xuyên suốt `src/`.

---

## [v7.75] — 2026-12-27
### Đại Tái Cấu Trúc — Giai Đoạn 1: Lưới An Toàn với 16 Behavioral Unit Tests (`tests/test_behaviors.py`)
- **`tests/test_behaviors.py`** *(mới)*: Xây dựng 16 bài test hành vi đóng băng toàn bộ quy tắc cốt lõi trước khi tách code: dẫn đường KPM2 Map 76 & Map 5 (độ dài vòng tường, `_snap_to_walkable`, đệm góc `±14px`), `0x1E` Diễm Vực chỉ báo không Khai Khẩu, giữ đúng số Khu thật trên Thượng Giới (`41..46`) & `0x16` mọi khu, `0x7F` đồng bộ `ch.map_id` Bí Cảnh, `SEND 0x11` & `RECV 0x51` cập nhật Khu, `0x49/0x46` lọc Boss triệu hồi Linh Thú hoang, hoàn thành Nguyên Khí `120/120`, PoE Gear Filter `AND/NOT`, tuyến 2-hop Map 20→17, `storage.py` atomic/corrupt-backup/prune, `log_suppressed` rate-limit, All-in Dash `1↔2` stack & lọc Pet bền 5 phút.
- **`tests/audit_suite.py`:** Nâng cấp quét đệ quy toàn bộ `src/**/*.py` (sẵn sàng cho `src/decoder/` và `src/modules/auto/`) và tích hợp bước `[5/5] Behavioral Unit Tests`.

---

## [v7.74] — 2026-12-27
### Đại Tái Cấu Trúc — Giai Đoạn 0: Hạ tầng `log_suppressed` & `src/storage.py` (Atomic JSON + Tự dọn rác `memory/`)
- **`src/diag_logger.py`:** Bổ sung `log_suppressed(tag, exc, cooldown_sec=60.0)` ghi nhận lỗi bị bắt có giới hạn tần suất (thread-safe, tự gộp số lần lặp, chống flood log).
- **`src/storage.py`** *(mới)*: Cung cấp `safe_load_json` (tự sao lưu `.corrupt.bak` nếu JSON hỏng), `atomic_save_json` (`.tmp` -> `os.replace`), và `prune_memory_files` (giữ tối đa 30 capture / 150 MB, log tối đa 14 ngày, tự dọn file legacy `dong_phu_cache.json` & `known_portals.json`).
- **`src/main.py`:** Kích hoạt `prune_memory_files` khi khởi động app (< 5ms).

---

## [v7.73] — 2026-12-27
### Vá lỗi nhận diện sai Khu & chạy nhầm vào Khai Khẩu / Sự kiện diễn ra ở Khu khác
- **`src/packet_decoder.py`:**
  - **Bỏ quy tắc xóa kênh Thượng Giới (`or map_id in _tg_map_ids`) trong `RECV 0x7B`:** dữ liệu thực tế cho thấy Thượng Giới (`41..46`) CÓ nhiều khu (vd Thái Hư Tinh Hà K21) và `ch_val >= 0` chính là số khu 0-based (`0 = Khu 1, 1 = Khu 2, 4 = Khu 5...`), còn khi sự kiện mở mọi khu server tự gửi `ch_val = -1`. Nhờ đó Khai Khẩu & các sự kiện Thượng Giới giữ đúng số khu thật, không bị ép về `0 (Mọi khu)`.
  - **Cập nhật `ch.channel` tức thời** từ thêm 2 nguồn nữa: gói dịch chuyển chọn thẳng khu (`SEND 0x11 <map> <ch_0based>`) và thông báo đổi khu trong `RECV 0x51` (`"sang/vào/đổi Khu X"`), bên cạnh `RECV 0x68` (Tổ đội) và `SEND 0x15 c0` (đổi khu).
- **`src/modules/auto_helper.py`:**
  - **Siết chặt kiểm tra khu trên cả 7 luồng sự kiện (`Khai Khẩu`, `Linh Thú`, `Lôi Vân`, `Nguyên Khí`, `Quy Khư`, `Liệt Phùng`, `Đoạt Xá`):** khi sự kiện chỉ mở ở 1 khu cụ thể (`ev_ch > 0`), bắt buộc `ch.channel > 0 and ev_ch == ch.channel` (nếu tool chưa xác định được khu hiện tại `ch.channel == 0` thì tuyệt đối không đoán bừa là trùng khu).

---

## [v7.72] — 2026-12-27
### Nâng cấp `✨ Auto Vẽ KPM2` phủ 1/2 hoặc Toàn Bản Đồ (BFS + 2-opt) & sửa triệt để lỗi vẫn dí theo Pet không cần bắt sau 6.5 giây
- **`src/modules/auto_helper.py`:**
  - **`✨ Auto Vẽ KPM2` (`_on_route_auto_generate_menu` + `_on_route_auto_generate`):** thay cơ chế bắn 8 tia ngắn `660px` bằng menu 4 chế độ phạm vi: **`🗺 Toàn Bản Đồ (Cả Map)`**, **`🌗 Nửa Trái Map (1/2 Trái)`**, **`🌓 Nửa Phải Map (1/2 Phải)`**, và **`🎯 Nửa Map Quanh Nhân Vật`**.
    - Dùng BFS quét toàn bộ vùng đi được thông với nhân vật trên sơ đồ tĩnh KPM2, chấm điểm độ thoáng (ưu tiên tâm phòng/lòng đường rộng, né cổng `>= 220px`), lấy mẫu đều `11–18` điểm và tối ưu vòng khép kín bằng Nearest-Neighbor + 2-opt chống cắt chéo.
  - **Sửa triệt để lỗi vẫn dí theo Pet không cần bắt:** gói `RECV 0xB5` chỉ gửi 1 lần khi thú xuất hiện, nên sau `6.5s` bản cũ xóa `eid` khỏi `wb_map` làm `Farm Quái` quên mất đó là thú Địa/Huyền/Linh/Phàm và quay lại dí đánh. Nay lưu bền `_ignored_beast_eids` **5 phút** (kết hợp cả `_beast_blacklist` khi đã hụt 2/2) để `Farm Quái / Chạy Bãi` bỏ qua tuyệt đối.

---

## [v7.71] — 2026-12-27
### Tùy chọn chỉnh âm thanh riêng cho thông báo hoàn thành sự kiện
- **`src/modules/auto_helper.py` (Tab `🤖 Auto → Cài đặt`):** Thêm ô chọn âm thanh riêng **`Xong SK:`** (`event_done_sound_profile`, mặc định `xianxia_guzheng`) kèm nút nghe thử `🔊` ngay dưới ô chọn âm thanh `Sắp mở:`.
- **`src/main.py` (`_handle_map_event_completion`):** Phát đúng profile âm thanh người dùng chọn thay vì cố định cứng.

---

## [v7.70] — 2026-12-27
### Vá lỗi Uyên Khích không chạy khi đứng ở Khu > 1 (vd Khu 7, đã tắt Farm)
- **Nguyên nhân từ `ws_Megumi_G1S1_20261227_032439.json`:** Megumi đang ở **Map 5 (`Kim Sa Hạp Cốc`), Khu 7**, nhưng gói `RECV 0x7B` của Uyên Khích (`etype = 0x16`) gửi `ch_val = 0`, khiến bộ giải mã cũ gán nhầm `channel = 1` → điều kiện `uk_ch == ch_lv.channel` (`1 == 7`) luôn sai nên Uyên Khích bị bỏ qua dù đã tắt Farm.
- **`src/packet_decoder.py`:** Đặt `ev_channel = 0` (mọi khu) cho `etype == 0x16` (Uyên Khích); quy tắc tự bỏ qua Uyên Khích khi đang bật `🌀 Farm` ở Khu > 1 vẫn giữ nguyên chính xác.

---

## [v7.69] — 2026-12-27
### Diệt tận gốc lỗi cà giật trượt sườn tường trong Bí Cảnh (`Frontier Explorer` -> 4-Hướng Chính + Tremaux + Kiểm tra tiến độ tới đích)
- **Phân tích nguyên nhân từ `ws_Megumi_G1S1_20261227_022357.json`:**
  1. **Trượt sườn tường đánh lừa bộ đếm kẹt:** Megumi cạ dọc bức tường trái `x = 8340` và trượt lên xuống giữa `y = 14798 ↔ 15058` (`250px`), vượt ngưỡng `> 24px` khiến bộ đếm kẹt cũ liên tục bị reset về 0.
  2. **Đích kéo chéo sang tâm ô sau tường (`512px`):** khi vượt ranh `y = 14848` giữa ô `(16,28)` và `(16,29)`, hướng chéo đổi ngược làm nhân vật cà giật lên xuống vĩnh viễn.
  3. **Hết hạn `last_ts` khi chạy hành lang lâu không có gói `0x7F`:** server chỉ gửi `0x7F` khi đổi linh khí/mở phòng mới.
- **`src/modules/auto_helper.py` (`🏰 Bí cảnh`):**
  - Chuyển sang **4 hướng chính Đông/Nam/Tây/Bắc** (`520px` thẳng theo trục từ vị trí hiện tại, không kéo chéo cạ sườn tường).
  - Nâng cấp bộ giám sát kẹt theo **tiến độ giảm khoảng cách tới đích (`goal_progress`)**: nếu không tiến gần đích thêm `>= 38px` trong `0.70s` (kể cả khi đang trượt ngang dọc tường) → lập tức đánh dấu cạnh tường bị chặn `60s` và rẽ ngay sang hướng thông thoáng.
  - Áp dụng **Tremaux chống lặp vòng** (đếm số lần thăm mỗi ô `visited_counts`, phạt nặng quay đầu `+5000` trừ khi 3 hướng kia đều bị tường chặn) & tự giữ tươi `dg_st["last_ts"]` suốt thời gian ở trong map Bí Cảnh.

---

## [v7.68] — 2026-12-27
### Vá lỗi nóng `NameError: name 'BOSS_ID_TO_INFO' is not defined` khi Boss thế giới spawn (`RECV 0x49`)
- **`src/packet_decoder.py`:** Bổ sung import `BOSS_ID_TO_INFO` (từ `boss_catalog`) và `Set` (từ `typing`) ở đầu file để nhánh lọc Boss triệu hồi tại `RECV 0x49` chạy sạch không lỗi.

---

## [v7.67] — 2026-12-27
### Bỏ qua hoàn toàn Boss triệu hồi bởi Linh Thú hoang trên cả Auto Đánh Boss lẫn Farm Quái / Chạy Bãi
- **`src/packet_decoder.py` (`RECV 0x49` & `RECV 0x46`):**
  - Bổ sung kiểm tra `max_hp < 1_000_000` (ngoài `BOSS_ID_TO_INFO`) và `is_real_boss_kind` ngay tại luồng `RECV 0x49` (ngoài map Bí Cảnh `map_id < 200`), tự gom `eid` của mọi Boss triệu hồi bởi Linh Thú hoang vào `_summoned_boss_eids`.
  - Lọc bỏ trực tiếp các `eid` này khỏi `nearby_mobs` (`RECV 0x46`), đảm bảo **Boss Radar, Auto Đánh Boss và Farm Quái / Chạy Bãi đều bỏ qua 100%** (không báo, không đuổi, không cắm mặt đánh Boss triệu hồi không có drop).

---

## [v7.66] — 2026-12-27
### Vá lỗi lớn Bí Cảnh không nhận `map_id` (`211 Vạn Yêu Khích`) & bỏ qua hoàn toàn Linh Thú hoang dưới bậc tối thiểu (vd Địa giai khi lọc Thiên giai)
- **Phát hiện cực kỳ giá trị từ `ws_Megumi_G1S1_20261227_011154_p01.json` + `011210.json`:**
  1. **Lỗi `ch.map_id` kẹt ở map ngoài (`44`) khi đã vào Bí Cảnh (`211 Vạn Yêu Khích`):** gói `RECV 0x7F` báo rõ `map_id = 211`, nhưng `ch.map_id` không tự đồng bộ nên toàn bộ nhánh Bí Cảnh (`int(ch.map_id) >= 200`) và `handle_dungeon_event` (`eye_broken`, `tier_bao`, `boss_down`) đều bị bỏ qua!
  2. **Lỗi cắm mặt đánh Linh Thú Địa giai (`eid=105`, `tier=3`):** nhánh bắt thú đã bỏ qua vì `beast_min_tier = Thiên (4)`, nhưng thực thể thú vẫn nằm trong `nearby_mobs` (`0x46`) nên `Farm Quái` khóa mục tiêu đánh mãi; ngoài ra nhánh bắt thú cũ vẫn đuổi thú khi `tier < 0` (chưa đọc xong bậc).
- **`src/packet_decoder.py`:**
  - Tự động đồng bộ `ch.map_id = int(dg_7f["map_id"])` ngay khi nhận gói `RECV 0x7F` (`map_id >= 200`).
- **`src/modules/auto_helper.py`:**
  - Lưu thêm `_slot_dungeon_map[slot_key]` khi nhận `0x7F` để cả `handle_dungeon_event` (đồng thời cộng đúng `eyes_broken`) lẫn vòng chạy `🏰 Bí cảnh` luôn nhận đúng `map_id` Bí Cảnh dù mở tool giữa chừng.
  - Siết chặt lọc bậc thú `beast_min_tier` trên cả **`1a-beast`**, **`1a-beast-event`** (`btier < min_btier` bị bỏ qua tuyệt đối kể cả khi chưa rõ bậc) và **`_tick_farm_mobs`** (loại bỏ `eid` của mọi Linh Thú hoang dưới bậc tối thiểu khỏi danh sách `all_mobs` để không bao giờ cắm mặt vào đánh thú Địa/Huyền/Linh/Phàm).

---

## [v7.65] — 2026-12-27
### Tách riêng nút `🏰 Bí cảnh` khỏi `☁ Sự kiện` & đại tu AI Tự Khám Phá Mê Cung Bí Cảnh
- **Phân tích nguyên nhân từ `ws_Megumi_G1S1_20261227_005100_p01.json` + `005223.json` (`map_id = 214 Huyết Hải Khích`):**
  - Bí Cảnh (`map_id >= 200`, trừ 227) là mê cung nhiều phòng rất lớn (`~300×240` ô) sinh động, **không có trong `static_maps.json`**.
  - Bản cũ chỉ biết chạy tới quái đang hiện trong tầm mắt (`alive_dg`), hễ dọn xong 1 phòng (`alive_dg == []`) là đứng im chết trân, không tự đi tìm phòng tiếp theo, không nhớ tọa độ Boss (`eid >= 900000`), không gỡ kẹt tường mê cung, và bị gộp chung vào nút `☁ Sự kiện`.
- **`src/modules/auto_helper.py`:**
  - **Tách riêng nút `🏰 Bí cảnh` (`auto_dungeon`)** nằm độc lập trên thẻ từng cửa sổ (cạnh mục `🌀 Farm`), tách biệt hoàn toàn với `☁ Sự kiện` (`auto_event`).
  - **AI Tự Đi Bí Cảnh 5 tầng hoàn chỉnh:**
    1. **Tự bật Auto-Combat** khi đang càn quét trong Bí Cảnh.
    2. **Tự nhận diện & lưu tọa độ Boss (`boss_xy`)** từ `RECV 0x46` (`eid >= 900000` hoặc `HP >= 200k`); ưu tiên tích đủ Bảo Phẩm / phá ≥ 3 Trận nhãn rồi mới quay lại kết liễu Boss.
    3. **Chế độ Tự Khám Phá Mê Cung (Frontier Explorer):** chia bản đồ thành lưới ô `512×512px`, tự ghi nhận các ô đã thăm + các cạnh tường vừa chạm, tự xoay hướng mở sang phòng chưa thăm kèm Dash dọc hành lang ngay khi phòng hiện tại hết quái.
    4. **Tự học tường & gỡ kẹt mê cung:** khi kẹt `>= 0.65s` tự đánh dấu cạnh tường vào `NavGrid`, xoay sang nhánh thông thoáng, và tạm bỏ qua 8s quái nằm sau tường phòng khác.
    5. **Pha 3 & Pha 4:** Boss ngã tự chạy vào tâm `boss_xy` chạm mở Hòm Cuối, sau đó đứng chờ đủ 10 phút rồi gửi `0x1e` tự thoát.

---

## [v7.64] — 2026-12-27
### Đại phẫu lõi dẫn đường KPM2 (`NavGridManager` + `_nav_step_target`): Diệt tận gốc lỗi đâm tường trên toàn bộ tính năng & tự đổi vòng gần nhất ở Uyên Khích
- **Phân tích nguyên nhân gốc từ `ws_Megumi_G1S1_20261227_002402.json` (Map 76 `Thiên Ma Cổ Điện`):**
  1. **Tường dày 5 ô (`row 46..50`) ngăn giữa `(98,51)` và Khe #0 `(98,41)`:** đường chim bay chỉ `620px`, nhưng đường vòng KPM2 thực tế dài tới **`6180px`** (~96 ô vòng sang tận `x=57`).
  2. **A\* cũ bị nghẽn & trả `None`:** trọng số cũ phạt `1.28×` ô chưa đi + `+1.25` kề tường (trong khi heuristic chỉ `1.0`) khiến A\* tràn bộ đếm `max_nodes=1200` trước khi vòng hết tường, trả `None`.
  3. **`_nav_step_target` trả thẳng `(tx, ty)` khi A\* trả `None`:** thay vì dừng hoặc báo không đi được, nó đẩy nhân vật lao thẳng vào tường (ảnh hưởng chung tới Uyên Khích, Hư Không Liệt Phùng, Quy Khư, Đoạt Xá, Farm Quái, Nhặt đồ, Theo Đội Trưởng).
  4. **Nhiễu tường ma từ `nav_grid.json` cũ:** ngay cả khi đã có bản đồ tĩnh KPM2 chuẩn 100%, `is_tile_blocked` vẫn đọc thêm `self._blocked` tự học cũ nên đánh dấu oan ô đi được thành tường.
  5. **Bỏ qua A\* ở cự ly `< 220px` & cắt góc tường khi kéo thẳng dây:** `has_line_of_sight` tia mảnh 0px không có đệm thân nhân vật.
- **`src/nav_grid.py` (`NavGridManager`):**
  - Tin cậy tuyệt đối bản đồ tĩnh `KPM2` khi map có trong `_static_maps` (bỏ nhiễu tường ma `nav_grid.json`).
  - Nâng cấp **Weighted A\*** (`f = g + 1.25h`, `max_nodes = 4500`, bỏ phạt `1.28×` trên map tĩnh, giảm phạt kề tường `1.25 → 0.35`) kèm **cache 0.45s** & **tự dịch đích (`_snap_to_walkable` ≤ 3 ô)** nếu tâm vòng/quái nằm trên mép tường.
  - Bổ sung đệm thân **`±14px`** trong `has_line_of_sight` khi kéo thẳng dây (string-pulling) để không cạ góc tường.
  - Thêm hàm **`estimate_path_cost(...)`** trả chiều dài đường đi KPM2 thực tế (px) hoặc `None` nếu bị tường kín chặn.
- **`src/modules/auto_helper.py`:**
  - `_nav_step_target`: ép ngưỡng kích hoạt `<= 64px` (không bỏ qua A\* ở cự ly gần tường) và **tuyệt đối không trả `(tx, ty)` đâm xuyên tường** khi A\* trả `None` trên map đã có KPM2.
  - **Uyên Khích Pha 1:** đo chiều dài đường đi KPM2 thực tế (`estimate_path_cost`) cho tất cả khe đang mở; nếu khe được chia bị tường kín chặn hoặc phải vòng tường quá xa (`> 2200px` và `> 2×` khe gần nhất — như `6180px` vs `468px` trên Map 76) thì **tự động đổi ngay sang khe gần nhất có đường thông thoáng**!

---

## [v7.63] — 2026-12-27
### Chuông báo & Thông báo khi hoàn thành / kết thúc sự kiện trong map
- **`src/packet_decoder.py` (`_parse_loi_van_clouds_0x7b`):**
  - Giải mã trực tiếp cờ `has_reward` + chuỗi `reward_str` (phần thưởng sự kiện) và bổ sung 2 trường `map_event_completed` & `active_map_events_0x7b` cho các sự kiện trong map: **Nguyên Khí Triều (`0x0D`, đạt `120/120` điểm)**, **Hư Không Liệt Phùng (`0x0C`, đóng 3 cổng nhận quà)**, **Đoạt Xá Tà Tu (`0x10`, diệt Thủ Lĩnh nhận quà)**, **Quy Khư Triều Tịch (`0x11`, diệt Hải Thú Vương nhận quà)**, **Lôi Vân Tụ Đỉnh (`0x09`)**, **Bia Truyền Thừa (`0x0E`, `5/5`)**, và **Uyên Khích (`0x16`)**.
- **`src/main.py` (`_handle_map_event_completion`):**
  - Bắn Toast xanh ngọc (`🎉 Hoàn thành sự kiện: ...`), Tin Nhanh, Log, và phát âm thanh **Đàn Tranh Cổ Phong (`xianxia_guzheng`)** phân biệt rõ với chuông Boss và Sáo Thượng Giới sắp mở.
  - Chỉ báo cho sự kiện nhân vật đang ở trong map (hoặc có `has_reward` cá nhân), tự chống báo trùng theo `(eid, map_id)` trong 10 phút khi nhiều acc cùng hoàn thành 1 sự kiện.
  - Có thêm nhánh fallback bắt lúc sự kiện `phase=2` trên map hiện tại kết thúc & biến mất khỏi gói `0x7B` trong khi nhân vật vẫn ở nguyên map.

---

## [v7.62] — 2026-12-27
### Nâng cấp All-in Dash: Không để vượt quá 2 stack, vừa chạm 2 stack lập tức xả về 1 liên tục không hụt nhịp
- **`src/modules/auto_helper.py`:**
  - **Phân tích nguyên nhân từ `ws_Megumi_G1S1_20261227_000614.json`:**
    1. All-in cũ dùng ngưỡng `>= 0.98` (đốt sạch `3 → 2 → 1 → 0` stack ngay 4s đầu).
    2. `_get_dash_charges` phạt quá nặng khi kẹt animation (`0.45s` không thấy `SEND 0x28` liền ép tụt `max_stacks = 2` và kẹp `chg = 1.15`), gây khựng nhịp 2.8–3.2s.
    3. Ba nhánh All-in vẫn dùng bán kính né cổng cũ `320px` và giới hạn khoảng cách đáp hẹp nên nhiều nhịp cả 2 hướng tiếp tuyến đều bị từ chối.
  - **Cơ chế mới:**
    - **Giữ nhịp cứng `1 ↔ 2` stack:** Hễ `d_chg >= 1.98` (vừa chạm 2 stack) và cách lần lướt trước `>= 0.62s` là lập tức lướt xả về 1 stack (vừa không bao giờ chạm 3 stack, vừa luôn chừa 1 stack dự phòng né Tuyệt Sát).
    - **Chống kẹt animation:** Nếu bấm lướt bị animation chiêu nuốt (sau `0.35s` không thấy `SEND 0x28`), mở khóa `_boss_last_dash_ts = 0` để thử lại ngay ở tick kế tiếp thay vì trừ oan stack; chỉ đồng bộ hạ ước lượng khi trượt 3 lần liên tiếp.
    - **Chống bỏ lỡ nhịp:** Hạ bán kính né cổng All-in `320px → 165px`, nới tầm đáp + kiểm tra tường `KPM2`, và thêm fallback lướt theo hướng di chuyển / xuyên Boss khi cả 2 góc tiếp tuyến bị kẹt.

---

## [v7.61] — 2026-12-26
### Gỡ bỏ hoàn toàn mọi thông báo & đồng hồ cây/quả Động Phủ (giữ nguyên Auto Luyện Đan)
- **`src/game_slot_widget.py`:**
  - Xóa nhãn `lbl_herb_timer` (`🌱 HH:MM:SS` / `🌿 Thu hoạch!`), timer `_herb_timer`, hàm `set_dong_phu_herbs()` và `_refresh_herb_timer()` khỏi thanh tiêu đề tên nhân vật.
- **`src/main.py`:**
  - Xóa hoàn toàn bộ kiểm tra định kỳ `_dp_alert_timer`, `_check_dong_phu_alerts` (Toast + Sticker Tag + Log cây/Anh Quả chín) và cache `_dong_phu_cache` (`dong_phu_cache.json`).
  - Giữ nguyên toàn bộ luồng đọc lò đan (`furnaces`) và `_alchemy_cache` cho chức năng Tự Luyện Đan (`🔥 Đan`).

---

## [v7.60] — 2026-12-26
### Thông báo toàn thế giới ngay khi `Ngũ Hành Vực Môn / Diễm Vực Môn` (`0x1E`) mở (CHỈ thông báo, KHÔNG Khai Khẩu)
- **`src/packet_decoder.py` (`_parse_loi_van_clouds_0x7b`):**
  - Mở rộng `thuong_gioi_upcoming` & `thuong_gioi_seen` để bắt `etype == 0x1E` (**Ngũ Hành Vực Môn (Diễm Vực)**) ở cả `phase == 1` và `phase == 2` (vì cổng này mở thẳng ở `phase == 2` kèm thông tin hệ, cảnh giới quái và số đội `X/3`).
  - Giữ nguyên whitelist chặt của `khai_khau_rifts` (`0x01, 0x05, 0x12, 0x13, 0x14, 0x15`) nên `0x1E` **tuyệt đối không bao giờ bị đưa vào Khai Khẩu**.
- **`src/main.py` (`_notify_thuong_gioi_upcoming`):**
  - Hiển thị rõ trạng thái `🔥 Đang mở: Ngũ Hành Vực Môn (Diễm Vực)` kèm map, tọa độ `(tx, ty)`, thời gian còn lại dạng `XpYYs` và chuỗi `status` (vd: `Hệ Hỏa · quái Nguyên Anh · 1/3 đội đã vào`).
  - Tự kéo dài thời gian chống báo trùng (`notified[eid]`) theo `rem_sec + 60s` để cổng tồn tại gần 1 tiếng không bị báo lặp; vẫn hỗ trợ tắt tiếng (mute) hoặc đổi tên trong mục **Cài đặt → Sự kiện Thượng Giới**.

---

## [v7.59] — 2026-12-26
### Gỡ bỏ nhắc nhở tưới nước Động Phủ (đã có Khôi Lỗi tự tưới)
- **`src/main.py` (`_check_dong_phu_alerts`):**
  - Xóa hoàn toàn nhánh nhắc tưới nước (`dry_ts`), chỉ giữ lại thông báo nhắc thu hoạch khi cây/Anh Quả Hạt đã chín (`ripe_ts`).

---

## [v7.58] — 2026-12-26
### Xóa sổ hoàn toàn "Cổng ma" gây cà giật trên Map 43 (`Hư Không Liệt Phùng`), nhận diện `Ngũ Hành Vực Môn / Diễm Vực Môn` (`0x1E`) & fix đọc bitmask `KPM2` Mini-Map
- **`src/modules/auto_helper.py`:**
  - Chấm dứt 100% tình trạng nhân vật cà giật tới lui giữa map (do `known_portals.json` tự học nhầm tọa độ các Khe Nứt/Bí Cảnh giữa bản đồ như `[4218, 1983]`, `[4067, 1923]` trên Map 43 làm "cổng ma"): `_load_known_portals()` nay **chỉ nạp tọa độ `doors` chính chủ** từ `wiki_official.json` / `wiki__data__world.json` và ngừng tự ghi cổng ma trong `handle_leader_action`.
  - Sửa `_build_minimap_snapshot` giải nén đúng 3-tuple `(w, h, wall_bitmask_bytes)` của `NavGridManager._static_maps` để Mini-Map `KPM2` vẽ đầy đủ địa hình tường tĩnh.
- **`src/packet_decoder.py`:**
  - Gắn tên chuẩn **`0x1E: "Ngũ Hành Vực Môn (Diễm Vực)"`** vào `_tg_etype_names` để tự động quét & thông báo toàn thế giới từ `RECV 0x7B`.

---

## [v7.57] — 2026-12-26
### Giai Đoạn 4 — Nhắc Tưới/Thu Hoạch `Anh Quả Hạt` (Động Phủ `0xA3`), ✨ Tự Sinh Vòng Chạy Bãi `KPM2`, 🗺 Bản Đồ Trực Quan `KPM2` & Đồng Hồ Đếm Ngược Khai Khẩu
- **Nhắc Tưới / Thu Hoạch `Anh Quả Hạt` & Dược Viên (`src/main.py`):**
  - Theo dõi định kỳ (30s/lần) toàn bộ luống trồng đã lưu từ `RECV 0xA3` (kể cả khi đã rời Động Phủ hoặc khởi động lại tool): tự động báo Toast + Sticker Tag + Log đúng khoảnh khắc **Anh Quả Hạt / Linh Dược cần tưới nước (`dry_ts`)** hoặc **đã chín ra Nguyên Anh Quả (`ripe_ts`)**.
- **✨ Tự Sinh Vòng Chạy Bãi từ `KPM2` (`src/modules/auto_helper.py`):**
  - Thêm nút **`✨ Auto Vẽ KPM2`** bắn 8 tia quét địa hình `KPM2` + danh sách cổng quanh vị trí đang đứng, tự động tạo & lưu vòng Chạy Bãi khép kín sạch tường & tránh cổng trong 1 click.
- **🗺 Bản Đồ Trực Quan `KPM2` (`src/minimap_dialog.py`, `src/modules/auto_helper.py`):**
  - Thêm nút **`🗺 Bản đồ`** mở cửa sổ Live Tactical Radar vẽ lưới tường tĩnh `KPM2`, vòng cổng `145px`, Tuyến Chạy Bãi, Sự kiện map, Boss sống và toàn bộ acc cùng map (tắt timer ngay khi đóng — 0% CPU nền).
- **Đồng Hồ Đếm Ngược Khai Khẩu Trực Quan (`src/modules/auto_helper.py`):**
  - Hiển thị thanh đếm ngược live (`còn Xs · 🟢 Đã nạp Turbo!`) ngay trong tab `🤖 Auto` mỗi khi có khe nứt đang canh Khai Khẩu (tự ẩn khi rảnh).

---

## [v7.56] — 2026-12-26
### Giai Đoạn 3 — Combat Meter Pro (`📊 Đo DPS` · Chuẩn hóa 50% Crit Cap & So sánh Trang bị Mốc A/B)
- **`src/packet_decoder.py`:**
  - Trích xuất realtime từng nhát đánh của nhân vật từ `RECV 0x4C` (`result["combat_hits"]`: `skill_id`, `target_eid`, `dmg`, `crit`).
- **Module mới `src/modules/dps_meter.py` (`📊 Đo DPS`) & `src/modules/__init__.py` / `src/main.py`:**
  - Hiển thị bảng phân tích DPS theo **từng kỹ năng** (tên tiếng Việt chính chủ từ 377 kỹ năng `combat.json`): *Tỷ trọng %, Non-Crit TB, Crit TB, Bội số Crit, Crit%, Hits/s*.
  - Tính **🎯 DPS Chuẩn Hóa tại Crit Cap (mặc định 50%, tùy chỉnh 1–100%)** để triệt tiêu hoàn toàn nhiễu RNG Crit khi đánh cọc gỗ 15–30s.
  - Hỗ trợ **📌 Lưu Mốc A → Đổi đồ → So sánh trực tiếp Mốc B vs Mốc A** (hiện ngay `% tăng/giảm DPS chuẩn hóa` tổng & riêng từng chiêu qua tooltip), tự reset khi ngừng đánh > 20s và tắt refresh UI khi tab ẩn (0% CPU thừa).

---

## [v7.55] — 2026-12-26
### Giai Đoạn 2 — Bộ Lọc Trang Bị Nâng Cao kiểu PoE Trade (`🎯 Lọc Đồ`), Bảng Kèo Chợ Trời, `🔨 Tẩy Pro` lọc 64 dòng theo ô đồ & Nhãn `🧭 2 chặng` Boss Radar
- **PoE-Trade Style Gear Filter Engine (`src/gear_filter_engine.py`, `src/gear_filter_dialog.py`):**
  - Parse đầy đủ cả **Linh Tính** (`..id:tier:val+...`, quy đổi chuẩn đơn vị `0.1%`) lẫn **Phúc Duyên** (`/<omen_id:tier:val>/`, gồm `#43 +% Tốc chạy` trên Giày!).
  - Hỗ trợ dựng **không giới hạn bộ lọc tự do kiểu Path of Exile Trade**: nhóm điều kiện **`AND`** (phải có tất cả), **`COUNT`** (khớp ≥ N dòng trong nhóm), **`NOT`** (loại trừ), lọc theo **Ô trang bị**, **Giá trần (LT)**, **Số dòng Min–Max** (săn phôi sạch 1–2 dòng), **Số dòng C5 / Full C5**, **Bậc C1–C5** & **Khoảng giá trị Min–Max** (lưu vào `memory/gear_filters.json`).
  - Nạp sẵn 7 mẫu khởi đầu theo đúng tiêu chí người dùng (*C5 STCM 77–95 + ≥2 Công/ST*, *Vũ khí C5 % Chí mạng*, *Dây chuyền C5 ST mục tiêu có trạng thái*, *Áo/Nón C5 Phòng thủ món + C5 Giảm ST Boss*, *Giày C5 Tốc chạy*, *Full C5*, *Phôi sạch 1–2 dòng C5*) — chỉnh sửa/nhân bản/bật tắt tự do.
- **Tích hợp vào `📈 Chợ` (`src/modules/market_scanner.py`):**
  - Tự động chạy Bộ Lọc trên **CẢ Hoán Bảo Đài (`RECV 0x81`) lẫn Chợ Trời (`RECV 0x9B`)** — nổ Sticker Tag + Âm báo ngay khi khớp.
  - Thêm bảng **`🎯 Kèo Lọc Đồ / Chợ Trời`** cố định ngay trong tab Chợ (không còn lo trôi log).
- **Nâng cấp `🔨 Tẩy Pro` (`src/modules/reforge_helper.py`) & `👹 Boss Radar` (`src/modules/boss_radar.py`):**
  - Thêm mục chọn **`Ô đồ`** trong `🔨 Tẩy Pro` tự lọc 64 dòng chính chủ chỉ hiện đúng các dòng có thể ra trên ô trang bị đang tẩy.
  - Gắn nhãn **`🧭 K{ch}`** + tooltip 2 chặng trên thẻ Boss ở các map không có Truyền Tống Trận (Địa Hỏa Ma Uyên, Âm Thủy Động, Vạn Khuẩn Linh Quật).

---

## [v7.54] — 2026-12-26
### Giai Đoạn 1 (Kế Hoạch Tổng Nâng Cấp) — Vá 6 lỗi crash `AttributeError`, Xóa EXP Meter, Hoàn thiện `KPM2` & Xây dựng `tests/audit_suite.py`
- **Vá triệt để 6 lỗi crash tiềm ẩn `AttributeError` (`src/modules/auto_helper.py`):**
  - Sửa nút `⇄ Đảo chiều tuyến` gọi nhầm `_refresh_route_points_list()` → `_refresh_route_map_combo(select_map_key=mk)`.
  - Sửa 4 lời gọi `_should_desync_dash(...)` (Bí Cảnh Auto-Clear, Bắt Linh Thú, Linh Thú Xuất Thế) → `_desync_dash_ready` + `_desync_mark_dashed`.
  - Sửa `_get_desync_offset(...)` (Linh Thú Xuất Thế) → `_desync_offset(...)`.
- **Gỡ bỏ hoàn toàn bảng EXP Meter (`src/modules/auto_helper.py`):**
  - Xóa UI `📊 EXP / giờ` (`exp_table`, nút `↺ Reset`) và vòng cập nhật `_record_exp_gain` / `_refresh_exp_table` theo yêu cầu, giảm tải UI và giải phóng không gian bảng Cài đặt.
- **Hoàn thiện điều hướng `KPM2` A\* & 2 chặng (`src/modules/auto_helper.py`):**
  - Đưa **Quy Khư Triều Tịch**, **Nhặt Đồ (Loot)** và **Theo Đội Trưởng (`Follow Leader`)** lên `_nav_step_target` (`KPM2` A\*).
  - Bổ sung kiểm tra tường tĩnh `KPM2` cho **Kiting Đánh xa** (tự trượt tiếp tuyến nếu sau lưng là tường thay vì lùi vào góc kẹt).
  - Tích hợp **tự động 2 chặng** cho cả nhánh **Theo Đội Trưởng** khi Đội trưởng sang map không có Truyền Tống Trận (vd Địa Hỏa Ma Uyên qua Long Uyên Phong).
- **Xây dựng bộ kiểm thử tự động `tests/audit_suite.py`:**
  - Tự động chạy `py_compile` (31 file), quét AST bắt lỗi `self._*` không tồn tại toàn codebase, kiểm tra `KnowledgeEngine` (64 dòng Linh Tính + lộ trình 2 chặng) và replay test gói tin thực tế (0 lỗi).

---

## [v7.53] — 2026-12-26
### Đợt 1 — Đồng bộ Kho Tri Thức chính chủ `/wiki/data/*.json`, Hợp nhất `KPM2` + Né cổng `165px`, Nâng cấp `Uyên Khích` & Tele 2 chặng cho Map không có Truyền Tống Trận
- **Kho Tri Thức chính chủ (`src/knowledge_engine.py` → `memory/knowledge/wiki_official.json`):**
  - Tự động tải & đồng bộ ngầm `gear2.json`, `world.json`, `combat.json` (TTL 6h trong `KnowledgeSyncWorker`): nạp đầy đủ **64 dòng Linh Tính** (tên Việt + Cương/Nhu + ô trang bị) vào `DEFAULT_AFFIX_NAMES`/`AFFIX_META`, **103 Đồ Đỏ / Linh Văn Đỏ**, **45 bản đồ + tọa độ cửa cổng (`doors`)**, **377 kỹ năng**.
- **Hợp nhất điều hướng `KPM2` A\*, lọc tường khi né Tuyệt Sát & dọn sạch toàn bộ ngưỡng né cổng `340px` cũ (`src/modules/auto_helper.py`):**
  - Thêm `_nav_step_target` (`KPM2` A\*) tích hợp cho **Lôi Vân Tụ Đỉnh**, **Nguyên Khí Triều**, **Uyên Khích (Pha 1, 2, 3)** và **Đi bộ 2 chặng**.
  - Lọc tường tĩnh `KPM2` (`is_tile_blocked` + `has_line_of_sight`) khi chọn điểm né **Tuyệt Sát / AoE Boss** để tuyệt đối không lùi đập lưng vào tường.
  - Dọn sạch toàn bộ 18 vị trí còn giữ ngưỡng né cổng `340px`/`260px` cũ về ngưỡng gọn `165px`/`150px` và nạp thêm tọa độ cổng từ `wiki_official.json`.
- **Nâng cấp `Uyên Khích` (`src/modules/auto_helper.py`):**
  - **Pha 1 (`stage_g == 1`):** Chia đều cố định **mỗi acc đứng 1 khe nứt riêng** (`slot_idx % len(active_rifts)`), đánh quái quanh khe của mình để tích đủ `02:00` + `15/15 yêu thú` (không còn chạy qua chạy lại giữa 3 khe mỗi 4 giây).
  - **Pha 2 (`Khích Nhãn Yêu`):** Cả team tụ lại ngay bằng `KPM2` A\* + Dash (`165px`) áp sát `≤ 180px` (có Desync offset).
  - **Pha 3 (`Rương Uyên Khích`):** Dùng `KPM2` A\* né Cổng Uyên Môn (`m=tx.ty`) tới đúng Rương `c=tx.ty`.
- **Tự động dịch chuyển 2 chặng cho Map không có Truyền Tống Trận (`src/knowledge_engine.py`, `src/modules/auto_helper.py`):**
  - `get_two_hop_route(map_id)` tự nhận diện **Địa Hỏa Ma Uyên (Map 20)** → tele đúng kênh tới **Long Uyên Phong (Map 17)** rồi tự chạy `KPM2` A\* + Dash xuyên qua đúng cửa cổng `(110, 21)` vào Map 20 (tương tự cho **Âm Thủy Động** qua Hắc Vụ Trạch, **Vạn Khuẩn Linh Quật** qua Thiên Niên Cổ Lâm).

---

## [v7.52] — 2026-12-26
### Nâng cấp `Hư Không Liệt Phùng` (dùng KPM2 A\*), chặn Linh Thú cắt ngang sự kiện map lớn & nới lỏng né cổng chuyển map
- **`src/nav_grid.py` & `src/modules/auto_helper.py` (Nới lỏng né cổng thông minh nhờ sơ đồ `KPM2`):**
  - Giảm bán kính né cổng trong `NavGridManager` (`_PORTAL_AVOID_R`) từ `320px` → **`145px`** (~2.2 ô), và trong `_steer_avoid_portals` từ `340px / 420px` → **`135px / 195px`** (chỉ bẻ hướng khi thực sự lao thẳng vào lõi cổng `inward > 0.25`, đi ngang song song qua lối hẹp cạnh cổng **không bị chặn/đẩy lùi**).
  - Giảm bán kính cấm Dash gần cổng (`_is_point_near_portal`) từ `260px / 340px` → **`150px / 165px`**.
- **`src/modules/auto_helper.py` (Chặn Linh Thú cắt ngang & nâng cấp `Hư Không Liệt Phùng`):**
  - Khi trên map hiện tại đang diễn ra sự kiện map lớn (`Hư Không Liệt Phùng`, `Nguyên Khí Triều`, `Đoạt Xá Tà Tu`, `Quy Khư Triều Tịch`, `Lôi Vân Tụ Đỉnh`), tạm nhường ưu tiên để sự kiện chạy liền mạch, **không để Linh Thú hoang dã ven đường cắt ngang kéo ngược nhân vật**.
  - Nâng cấp `Hư Không Liệt Phùng` sử dụng `NavGridManager.find_next_waypoint` (`KPM2`) để vạch đường mượt qua các đảo nổi & khe tường thay vì đi thẳng thô.
  - Sửa lỗi gõ nhầm `self._nearby_mobs` → `self._slot_nearby_mobs` trong nhánh Bí Cảnh & Đoạt Xá Tà Tu.

---

## [v7.51] — 2026-12-26
### Sửa triệt để Khai Khẩu nhầm sự kiện (chuyển sang Whitelist 6 loại cổng) & Tự chơi sự kiện Thượng Giới `Đoạt Xá Tà Tu` (`etype=0x10`)
- **`src/packet_decoder.py`:**
  - **Chấm dứt 100% nhầm lẫn Khai Khẩu:** Đổi `khai_khau_rifts` từ blacklist sang **Whitelist tuyệt đối** chỉ gồm đúng 6 loại khe nứt / cổng bí cảnh (`0x01 Kim Quang Linh Vực`, `0x05 Cổ Tu Động Phủ`, `0x12 Lôi Kiếp Khích`, `0x13 Huyết Hải Khích`, `0x14 Hư Thiên Khích`, `0x15 Vạn Yêu Khích`). Tuyệt đối không bao giờ nhầm `0x10 Đoạt Xá Tà Tu`, `0x04 Dị Bảo`, `0x0F Linh Thú`, v.v. vào Khai Khẩu nữa!
  - Thêm tên `0x10: "Đoạt Xá Tà Tu"` và `0x12: "Lôi Kiếp Khích"` vào danh mục sự kiện Thượng Giới (`_tg_etype_names`) và tách riêng luồng giải mã `doat_xa_ta_tu` (`hu_left`, `is_leader`, `leader_hp_pct`, tọa độ `(cx, cy)`).
- **`src/modules/auto_helper.py` & `src/main.py`:**
  - Thêm **Ưu tiên 1g — Tự chơi `Đoạt Xá Tà Tu`** trong công tắc **`☁ Sự kiện`** (áp dụng sẵn Desync Engine lệch pha giữa các acc, NavGrid A* tránh tường & tránh cổng): tự tới doanh trại canh sẵn khi sắp mở (`≤ 35s`), tự áp sát dọn `Đoạt Xá Tà Tu` / `Tà Tu Nguyên Anh` trong 3 đợt (đạt mốc `≥ 3 Nguyên Anh` nhận thưởng góp sức), và tự bám sát **Tà Tu Thủ Lĩnh** theo tọa độ realtime trong `0x7B` (đạt `≥ 3%` sát thương Thủ Lĩnh).

---

## [v7.50] — 2026-12-26
### Cập nhật bảng tên 10 mã dòng trang bị (`DEFAULT_AFFIX_NAMES`) xác minh 100% từ ảnh thật
- **`src/knowledge_engine.py`:**
  - Hiệu đính `101 = +Công` (Flat Công) và bổ sung 8 mã dòng đã đối chiếu 1-1 giữa gói `0x5E` với ảnh tooltip thật: `102 (+% Công)`, `103 (+% ST hệ của chiêu)`, `106 (+Sinh lực)`, `113 (+% Chí mạng)`, `118 (+% Kháng Ma Khí)`, `119 (+% Kháng Âm Hồn)`, `121 (+% Hút huyết)`, `152 (+% ST hệ Hỏa)` cho tab **`🔨 Tẩy Pro`**.

---

## [v7.49] — 2026-12-26
### Nâng cấp Quét Chợ Trời (Tứ Hải Phường Thị, Map 82): Fix `RECV 0x9B` top-level + Cách A (Tự chạy vòng chữ Z) & Cách B (Tự đọc ngầm khi đi ngang)
- **`src/packet_decoder.py`:**
  - Bổ sung `0x9B` vào danh sách opcode đơn top-level để giải mã trọn vẹn gói `RECV 0x9B 0x00` (danh sách 20 sạp khi vừa vào Map 82, vốn không bọc trong `0xDE`).
  - Bắt cờ `bazaar_too_far` từ thông báo `0x51` (`"Lại gần sạp hơn."`).
- **`src/modules/market_scanner.py` & `src/main.py`:**
  - **Cách A (Bấm nút `🏪 Sạp` — bấm lần nữa để dừng `⏹ Dừng Sạp`):** Tự chọn đúng acc đang đứng ở Chợ Trời (Map 82), lập lộ trình chữ Z ngắn nhất qua toàn bộ sạp đang bày hàng (`icon_count > 0`), tự chạy + Dash tiếp cận vào tầm tương tác (tự thu hẹp khoảng cách nếu server báo `"Lại gần sạp hơn."`, có chống kẹt & timeout 7.5s/sạp), mở đọc giá `15 f8 07` rồi tự đóng UI sạp ngay sau khi nhận `0x9B 0x01`.
  - **Cách B (Tự động khi bạn tự đi dạo trong Chợ Trời):** Khi nhân vật đang ở Map 82 đi ngang gần sạp chưa quét (`≤ 300px`), tool tự gửi lệnh đọc ngầm giá & tự đóng sạp ngay khi nhận kết quả (nhớ 90s không mở lại sạp đã quét, tuyệt đối **không** tự đóng sạp do người chơi bấm tay).

---

## [v7.48] — 2026-12-26
### Sửa lỗi `NameError: name 'g_i' is not defined` khi kích hoạt Turbo Khai Khẩu
- **`src/modules/auto_helper.py` (`_tick_boss_and_loot_movement`):**
  - Sửa lời gọi `self._arm_khai_khau_burst(g_i, s_i, ...)` thành `self._arm_khai_khau_burst(parsed_chk[0], parsed_chk[1], ...)` để dùng đúng chỉ số `(group_idx, slot_idx)` đã tách sẵn trong vòng lặp, chấm dứt lỗi `NameError` khi nhân vật vào tầm tương tác cổng Khai Khẩu (`≤ 220px`).

---

## [v7.47] — 2026-12-26
### Nhịp Dash `All in` mượt (không chạm 3 stack), Lắc lư mép bờ khi Boss vào vùng cấm (`KPM2`) & Bí Cảnh Auto-Clear (Giai đoạn 1)
- **Tối ưu nhịp Dash `All in` (`src/modules/auto_helper.py`):**
  - Điều chỉnh nhịp xả Dash liên tục nhưng không chồng lấn cắt ngắn quãng lướt (`CD = 0.85s` khi `≥ 2.2` stack, `CD = 1.05s` khi `≥ 1.0` stack — giữ Dash luôn vận hành mượt mà full-length `192px`, tuyệt đối không để đầy 3 stack, áp dụng cả lúc xoay quanh Boss lẫn lúc tiếp cận).
- **Lắc lư dọc rìa bờ khi Boss ở vùng không đi tới được (`src/modules/auto_helper.py`):**
  - Tận dụng lưới tường tĩnh `KPM2` (`NavGridManager`): khi Boss (vd `Trúc Đảo Huyền Quy` dưới nước Map 39) nằm trên ô tường/nước hoặc ô `52px` trước mặt bị chặn, nhân vật tự **lắc lư trái ↔ phải dọc tiếp tuyến rìa bờ** (và vẫn xả Dash dọc mép bờ ở chế độ `All in`) thay vì đâm tường bị kẹt.
- **Bí Cảnh Auto-Clear — Giai đoạn 1 (`src/packet_decoder.py`, `src/modules/auto_helper.py`, `src/main.py`):**
  - Giải mã gói trạng thái Bí cảnh `RECV 0x7F` (`map_id >= 200`, `linh_khi` score) + mốc `RECV 0x51` (`Trận nhãn vỡ`, `đạt Linh phẩm`, `đạt Bảo phẩm`, `Boss ngã / Rương cơ duyên hiện ra`, `mở Hòm Cuối`) — **tuyệt đối tách biệt, không bao giờ nhầm với Event Dị Hỏa**.
  - Cơ chế phân quyền: **ai vào Bí cảnh đầu tiên người đó làm** (vào sau `> 2s` không tranh làm; vào cùng lúc `≤ 2s` thì ưu tiên **Đội trưởng**).
  - Quy trình: tự dọn quái/Trận nhãn → đánh Boss → đợi đủ **`Bảo phẩm`** mới chạy chạm mở **Hòm Cuối** → **đứng chờ đúng 10 phút (`600s`) rồi tự thoát** (`SEND 0x1e`).

---

## [v7.46] — 2026-12-26
### Đưa dãy Toast Notification trở về góc trên bên trái (`src/toast_manager.py`)
- Đặt lại `ToastManager.reposition()` về góc trên bên trái (`x = 12, y = 44`) theo yêu cầu người dùng; vẫn giữ nguyên cơ chế chặn click xuyên nền (`mousePressEvent`), lớp đệm `0.45s` và hộp thoại xác nhận khi bấm `⏹ Tắt`.

---

## [v7.45] — 2026-12-26
### Tinh chỉnh điều kiện bỏ qua Uyên Khích ngoài Kênh 1 (`src/modules/auto_helper.py`)
- Chỉ tự động bỏ qua Uyên Khích khi nhân vật **đang bật treo máy (`Farm quái` / `Chạy bãi`) VÀ ở kênh `> 1`** (`want_farm and channel > 1`). Khi tắt Farm quái / Chạy bãi (chỉ bật `☁ SK`), nhân vật vẫn tự làm Uyên Khích bình thường ở mọi kênh.

---

## [v7.44] — 2026-12-26
### Thêm chế độ đánh Boss mới: **`All in`** (Áp sát tank Boss · Xả sạch Dash vừa hồi · Chỉ né Tuyệt Sát)
- **`src/modules/auto_helper.py`:**
  - Bổ sung lựa chọn **`All in`** (`all_in`) ngay trong dropdown kiểu đánh Boss của từng nhân vật (cạnh `Cận chiến` và `Đánh xa`).
  - Dùng tầm **Cận chiến** áp sát xoay quanh Boss, **tank thẳng mọi đòn AoE thường** (`flag_safe in (0, 1)`), **CHỈ né Tuyệt Sát** (vòng sáng an toàn `flag_safe in (2, 4)`, `_is_lethal_ult`, Đứng Yên, Côn Bằng bay, Bom vòng đỏ), và **xả toàn bộ stack Dash ngay khi vừa hồi (`≥ 0.95` stack, CD `0.35s`)**.

---

## [v7.43] — 2026-12-26
### Lọc sạch Boss triệu hồi bởi Linh Thú hoang (`· Triệu Hồi`, `#1410–1413`, `< 1M HP`) khỏi Radar & Thông báo Boss
- **`src/boss_catalog.py` & `src/packet_decoder.py`:**
  - Bổ sung từ khóa `"triệu hồi"` và dải ID `1400..1499` (vd `#1410 Bạch Trạch Yêu Hoàng · Triệu Hồi`, `#1412`, `#1413 Thiên Huyễn Kính Quân · Triệu Hồi`) vào `is_real_boss_kind()`.
  - Trong `_parse_live_bosses_0x58` (sau khi khớp `tail_masks` đa kênh để giữ nguyên căn lề byte), loại bỏ toàn bộ Boss triệu hồi và mọi Boss lạ ngoài catalog có `max_hp < 1.000.000`, tránh làm nhiễu bảng Boss Real-Time, thông báo Boss và logic tạm dừng Uyên Khích.

---

## [v7.42] — 2026-12-26
### Quét Chợ Trời (Tứ Hải Phường Thị · `RECV 0x9B`), So Giá Hoán Bảo Đài & Bỏ Qua Uyên Khích Ngoài Kênh 1
- **Quét Chợ Trời siêu nhanh (`src/packet_decoder.py`, `src/modules/market_scanner.py`, `src/main.py`):**
  - Giải mã trọn vẹn gói `RECV 0x9B` (`0x9B 0x00` danh sách 20 sạp + `0x9B 0x01` chi tiết vật phẩm, giá, chuỗi dòng/Linh Văn Đỏ, 0 desync).
  - Thêm nút **`🏪 Sạp`** ngay trong tab **`📈 Chợ`**: chỉ 1 bấm quét toàn bộ 20 sạp tại Tứ Hải Phường Thị (`SEND 15 f8 07 01 <zz(stall_id)>` mỗi `140ms`, tự đóng sạp khi xong ~`2.5s`) — đồng thời tự phân tích thụ động mỗi khi bạn bấm tay xem sạp.
  - Tự tính **phương hướng 8 chiều** (Bắc / Đông Bắc / Tây Bắc / ...) theo lưới 4×5 sạp của Map 82 so với vị trí nhân vật, và báo ngay (Log + Toast bên phải + Sticker Tag + Chuông):
    - **🔴 Linh Văn Đỏ / Truyền Kỳ** (`extra` bắt đầu bằng `U`)
    - **🟠 Trang bị Cực Phẩm** (`≥ 6` dòng chỉ số)
    - **💰 Kèo rẻ hơn Hoán Bảo Đài `≥ 15%`** (kèm giá sạp, `%` rẻ hơn và giá tham chiếu Hoán Bảo Đài).
- **Bỏ qua Uyên Khích khi không ở Kênh 1 (`src/modules/auto_helper.py`):** Nếu `channel > 1`, tự động bỏ qua toàn bộ cả 3 pha sự kiện Uyên Khích.
- **Toast Notification (`src/toast_manager.py`):** Giữ nguyên dãy thông báo Toast ở góc trên bên phải vùng game với cơ chế chặn click xuyên nền.

---

## [v7.41] — 2026-12-26
### Nâng cấp `🔨 Tẩy Pro` — Máy Trạng Thái Tự Chọn Đá Theo 5 Tình Huống (Cương / Nhu), Nhịp Nhanh `450ms` & Đặt Tên `#ID`
- **`src/modules/reforge_helper.py`:**
  - **Phân định chuẩn 100% bên Cương (`101..112`, `150..159`, `190`) vs bên Nhu (`113..139`, `160..169`)** kèm nhãn `[C]` / `[N]` trên mọi dòng chỉ số.
  - **Bảng Quy Tắc Tự Chọn Đá cho 5 tình huống** (hỗ trợ đủ 20 loại đá Thường / Huyền / Thiên, mỗi ô đều có tùy chọn `⏹ Dừng (tự bấm)` để người dùng giữ toàn quyền kiểm soát):
    1. `0 dòng (Thường)`: Khai Linh (`#6910` / `#7758` / `#7759`) / Điểm Kim (`#6911`) / Dừng.
    2. `1 dòng sai bên` *(vd cần Cương mà Hóa Cốt để lại 1 dòng Nhu)*: Quy Nguyên (`#6917`) / Dừng — chống kẹt vĩnh viễn khi tẩy luyện sang sai họ!
    3. `1 dòng chưa đạt`: Tẩy Luyện (`#6913` / `#7687` / `#7688`) / Quy Nguyên / Dừng.
    4. `1 dòng đạt → ép dòng 2`: Ngưng Linh (`#7600` / `#7760` / `#7761`) / Thăng Phẩm (`#6912` / `#7685` / `#7686`) / Dừng.
    5. `2 dòng chưa đạt`: Hóa Cốt (`#6915`) / Tẩy Luyện / Quy Nguyên / Dừng.
  - **Dựng gói `SEND 15 89 04` khớp từng byte** cho mọi loại đá + tự học `mode` khi người chơi bấm tay.
  - **Nhịp nhanh `450ms` + chống dừng oan khi rớt 1 gói `0x5E`:** cho phép tự tiếp 1 nhịp khi `ACK=True` nhưng lỡ `0x5E`, kèm bộ đếm số lượng từng loại đá đã dùng trong phiên & báo chuông **`💎 Rơi Bảo Vật (Game gốc)`** khi đập thành công.
  - **Nút `✏` Đặt tên `#ID` vĩnh viễn** (lưu `memory/knowledge/affix_names_custom.json`).

---

## [v7.40] — 2026-12-26
### Khai thác trọn vẹn `Web.data`: 4 Âm thanh gốc của game, Bố cục World Map & Icon Boss còn thiếu
- **`src/knowledge_engine.py`:**
  - Trích xuất 4 hiệu ứng âm thanh gốc từ `resources.resource` (`drop_treasure`, `thuong_roar`, `thuong_recall`, `thuong_roar_seal`) và giải mã sang PCM `.wav` 44.1kHz stereo vào `assets/sounds/game_*.wav` bằng `PySide6.QtMultimedia.QAudioDecoder` (0 cần thư viện ngoài).
  - Trích xuất toàn bộ 4 file bố cục World Map (`worldmap_layout`, `worldmap_na_layout`, `worldmap_tg_layout`, `worldmap_lights`) ra `memory/knowledge/worldmap_layouts.json`.
  - Tự động bổ sung ảnh PNG gốc (`res/monsters/<id>/*`) vào `assets/boss_icons/` cho bất kỳ Boss nào còn thiếu icon (vd `#958 Huyết Nguyệt Đọa Tiên` hoặc Boss mới ở các bản cập nhật sau).
  - *(Đã kiểm chứng nhị phân `KPO1` & `KPB1/KPB2`: đây là dữ liệu hình chữ nhật `<BHHHH` đặt sprite cây/đá/nền hiển thị, không phải lưới va chạm hay tọa độ cổng nên không trộn vào `NavGridManager`.)*
- **`src/modules/boss_radar.py`:** Bổ sung 4 âm thanh gốc của game vào danh sách chọn chuông (`💎 Rơi Bảo Vật (Game gốc)`, `🐉 Thần Thú Gầm (Game gốc)`, `🌀 Triệu Hồi Thượng Giới (Game gốc)`, `⚡ Phong Ấn Thần Thú (Game gốc)`) dùng được cho cả Boss Radar, Nổ Hũ & Sự kiện Thượng Giới.

---

## [v7.39] — 2026-12-26
### Hiệu chuẩn Kho Tri Thức (`KPM2`, Map, Boss) & Sửa sai nhãn dòng Affix (`#107 = +% Sinh lực`) + Ghi rõ lý do dừng Tẩy Luyện
- **`src/knowledge_engine.py`:**
  - Sửa lưới tường tĩnh `KPM2`: chỉ đánh dấu tường với ô **`val >= 2`** (giữ nguyên ô `val == 1` là cầu/nước nông/trang trí đi được, không còn chặn nhầm).
  - Tách 9 vật phẩm rơi từ Boss (`5601..5609`, vd `Sơn Tiêu Hồn Cốt`, `Kết Đan Dịch`) sang `items` thay vì lọt vào `bosses`.
  - Hiệu chuẩn `DEFAULT_AFFIX_NAMES`: sửa **`107 = +% Sinh lực`** (xác minh thực tế trên dây chuyền `107:1:6`), gỡ các nhãn đoán chưa xác minh (`103/105/...`) để hiển thị trung thực `#<id>`, không bao giờ báo nhầm tên dòng.
- **`src/packet_decoder.py` & `src/boss_catalog.py`:**
  - Cho phép tên bản đồ Tier-1 từ `Web.data` ghi đè 7 tên map cũ/bẩn (`24 Thiên Lao`, `27 Phong Hồng Đạo`, `31 Tinh Vẫn Khư`, `34 Băng Phách Động`, `36 Chiến Trường Công Thành`, `38 Bát Hoang Võ Đài`, `82 Tứ Hải Phường Thị`), tự nạp thêm Boss `#958 Huyết Nguyệt Đọa Tiên`, và chặn `learn_map_name()` lưu chuỗi chứa ký tự điều khiển / `;` / `·` / `|`.
- **`src/modules/reforge_helper.py`:** Ghi đầy đủ lý do dừng (`event: "stop"`, `rolls_done`, `reason`) vào cả log UI lẫn `memory/logs/craft_YYYYMMDD.jsonl`.

---

## [v7.38] — 2026-12-26
### Thông báo Windows riêng cho Sự kiện, Xác nhận nút `⏹ Tắt` / chống bấm nhầm Toast & Bước C (`Protocol Co-Evolution` + `Telegraph KB`)
- **Nút bật/tắt thông báo Windows riêng cho Sự kiện (`src/modules/auto_helper.py`, `src/main.py`):**
  - Thêm checkbox **`🪟 TB Windows`** (`thuong_gioi_win_notify`) ngay cạnh `🔔 Chuông SK` trong cài đặt Sự kiện Thượng Giới để bật/tắt thông báo Windows độc lập (vẫn giữ Toast & Tin Nhanh trong tool).
- **Xác nhận đóng cửa sổ & chống bấm nhầm nút `⏹ Tắt` (`src/toast_manager.py`, `src/main.py`):**
  - Chuyển vị trí xếp chồng `ToastManager` sang **góc trên bên phải vùng game** (`x ≥ 370, y = 56`, tự cập nhật khi resize) — tách hoàn toàn khỏi Sidebar (nơi có nút `⏹ Tắt`) và chặn xuyên click (`mousePressEvent`).
  - Thêm lớp đệm chống kích hoạt kép `0.45s` sau khi đóng Toast + **hộp thoại xác nhận (`QMessageBox.question`, mặc định `No`)** khi bấm **`⏹ Tắt`** (đóng toàn bộ cửa sổ trong nhóm) hoặc bấm nút đóng toàn bộ ứng dụng khi còn cửa sổ đang mở.
- **Bước C — `src/knowledge_engine.py` & `src/main.py`:**
  - **Protocol Co-Evolution:** Trích xuất danh sách định danh C# miền game từ `Il2CppData/Metadata/global-metadata.dat` bên trong `Web.data` → lưu `memory/knowledge/metadata_symbols.json` và tự ghi Diff (`added_symbols` / `removed_symbols`) mỗi khi game cập nhật build mới.
  - **Telegraph Knowledge Base (Tier-3):** Tự học mẫu vùng chiêu `RECV 0x59` theo tên Boss ra `memory/knowledge/learned_telegraphs.json` (lưu gộp mỗi `45s` và tự flush khi tắt tool).
  - **Craft Empirical Stats & Overview:** Tổng hợp xác suất tẩy luyện thực nghiệm từ `memory/logs/craft_*.jsonl` và hiển thị toàn bộ tổng quan Kho Tri Thức (`knowledge_base`) trong tab **`🔍 WS → 🧠 Trạng thái`**.

---

## [v7.37] — 2026-12-26
### Patch 26/12/2026 (Linh Thú `≤ 25% HP`), Sự Kiện `Linh Thú Xuất Thế` (`0x0f`) & Bước B — Lưới Tường Tĩnh `KPM2` (`67` Map)
- **Bước B — `src/knowledge_engine.py` & `src/nav_grid.py`:**
  - Trích xuất ngoại tuyến toàn bộ lưới va chạm 2D `KPM2` (`res/maps/<map_id>/map`) từ `data.unity3d` bên trong `Web.data` → lưu nén bitmask zlib+base64 vào `memory/knowledge/static_maps.json` (**67 bản đồ**, nạp `<15ms`).
  - `NavGridManager` nạp sẵn tường tĩnh ngay từ bước 0 (`is_tile_blocked`, `has_line_of_sight`, và phạt cạ sát tường `+1.25` trong A*), giúp chạy bãi / né Boss / chạy sự kiện không còn đâm tường hay cần tự học lại tường từng map.
- **Sửa nhầm `Linh Thú Xuất Thế` (`0x0f`) với Khai Khẩu (`src/packet_decoder.py`, `src/modules/auto_helper.py`, `src/main.py`):**
  - Loại `0x0f` khỏi `khai_khau_rifts` (hết lỗi `⚡ Khai Khẩu` lao vào bắt khe nứt ảo), đặt tên chuẩn `"Linh Thú Xuất Thế"` và giải mã riêng vào `linh_thu_xuat_the[map_id]` (tọa độ `(cx, cy)`, `% HP`, phẩm chất thú).
  - Tích hợp vào `☁ Sự kiện` (có **Lệch Pha Tự Nhiên** & **NavGrid A\***): tự dẫn đường tới bãi `Linh Thú Xuất Thế`, theo dõi HP realtime 10Hz (`0x49` + `0x46`).
- **Áp dụng luật bắt Linh Thú mới (Patch `26/12/2026`):**
  - Chỉ ném `Khế Ước Phù` khi Linh Thú còn **`≤ 25% HP`** (nếu `> 25% HP` thì đứng trong tầm đánh để hạ máu, không ném phí phù).
  - Bắt trọn thông báo `0x51` mới: `"hồi lên trên 25%"` (đứt khế ước không mất phù → không blacklist, chờ đánh tụt lại) và `"hụt 2 lần"` (blacklist 10 phút con thú đó để chuyển sang việc khác).

---

## [v7.36] — 2026-12-26
### Hệ Thống Tri Thức Tự Học (`KnowledgeEngine` từ `Web.data`) & Tẩy Luyện Đến Dòng Mục Tiêu (`Target Affix`)
- **`src/knowledge_engine.py`:** Xây dựng trình trích xuất ngoại tuyến 100% Read-Only tự quét `Web.data` (`UnityWebData1.0` → `data.unity3d` qua `UnityPy`) theo `build_hash` trên luồng nền `QThread`, tự tạo `memory/knowledge/static_catalog.json` + `build_history.json` (đã trích xuất thực tế build `916c5c9915f2`: **307 gói JSON Tiếng Việt**, **405 vật phẩm**, **33 Boss**, **379 kỹ năng**, **90 Truyền Kỳ/Thiên Tứ**, **50 bản đồ**, **51 mẫu Affix**).
- **`src/packet_decoder.py` & `src/main.py`:** Tự nạp Tier-1 `static_catalog.json` khi khởi động và tự cập nhật mỗi khi game ra build mới.
- **`src/modules/reforge_helper.py`:** Hiển thị tên tiếng Việt cho từng dòng chỉ số trang bị (`+% Công`, `+% Chí mạng`...) thay vì `#101/#113`, và bổ sung dropdown **`Dòng mục tiêu`** cho phép tự tẩy dừng đúng khi trúng dòng mong muốn đạt `≥ Cấp dừng`!

---

## [v7.35] — 2026-12-26
### Sửa triệt để lỗi khựng/đứng im khi đánh Boss (`UYEN_BOSS_TYPES`), giữ chắc Đề xuất Boss & bảo vệ bảng Real-Time khỏi tab trong Bí cảnh
- **`src/modules/auto_helper.py`:**
  - Bổ sung `from boss_catalog import UYEN_BOSS_TYPES` sửa lỗi `NameError` bên trong `_has_non_uyen_boss_on_map()` (nguyên nhân gây ngắt toàn bộ vòng di chuyển/né/đánh Boss `70ms` ở bản `v7.32`).
  - Lưu `_recent_slot_boss_names` (`15s`) để khi Boss Lang Thang / Thế Giới (`Long Uyên Hắc Long`, `Thiên Niên Thụ Vương`...) vừa về `0 HP` thì `boss_killed` (`0x5a`) vẫn luôn khớp đúng acc vừa đánh và kích hoạt Top 3 Đề xuất Boss.
- **`src/main.py`:** Chặn tab đang ở trong Bí cảnh / Phụ bản (`map_id >= 100`) đẩy `0x58` rỗng làm xóa trắng bảng Boss Real-Time & làm mất chùm Đề xuất Boss của các tab đang ngoài thế giới.

---

## [v7.34] — 2026-12-26
### Tự bắn Thần Thức Tảo (`0ms`) cho `Hư Thiên Khích` (`etype=0x14`)
- **`src/modules/auto_helper.py`:** Tại đúng khoảnh khắc `Hư Thiên Khích` (`0x14`, khe ẩn trong vòng 10 ô) chuyển `phase=2` khi nhân vật đứng canh tại tâm vòng gợi ý (`<= 360px`), tự động bắn ngay `SEND 15 bd 05 00` (`Thần Thức Tảo`) ở `0ms` không chờ trễ, song song giữ nguyên Turbo `35ms` `SEND 0x12`.

---

## [v7.33] — 2026-12-26
### Bảo vệ 2 lớp chống đốt nhầm đá quý trong Tự Tẩy Luyện & thêm Craft Track Log (`craft_YYYYMMDD.jsonl`)
- **`src/modules/reforge_helper.py`:**
  - Giải mã gói `SEND 15 89 04` (`parse_reforge_send_pkt()`) để kiểm tra chính xác `stone_id` & `mode`: **chỉ khóa và chỉ cho phép gửi khi đúng `Tẩy Luyện Thạch` (`#6913`, `mode=1`)**. Tuyệt đối bỏ qua & chặn mọi đá chế tác khác (`Quy Nguyên Thạch`, `Ngưng Linh Thạch #7760`, `Định Tính Thạch`, `Phụ Linh Thạch`...) dù thao tác cuối cùng của người chơi là viên đá nào.
  - Thêm **Craft Track Log** chuyên biệt lưu vào `memory/logs/craft_YYYYMMDD.jsonl`: ghi nhận đầy đủ từng lần tẩy (`ts`, `char_name`, `gear_key`, `gear_item_id`, `stone_id`, `affixes: [{id, tier, val}]`, `tiers`, `max_tier`, `before_raw`, `after_raw`, `hit_target`) làm nền tảng cho tính năng **tẩy đến dòng mục tiêu** & nghiên cứu tỉ lệ.

---

## [v7.32] — 2026-12-26
### Tạm dừng Uyên Khích khi có Boss map khác & thay toàn bộ 6 âm thanh tổng hợp bằng mẫu thu âm thật
- **`src/modules/auto_helper.py`:** Thêm `_has_non_uyen_boss_on_map()` kiểm tra cả thực thể `0x49` và danh sách `0x58` tại `(map_id, channel)`. Khi map đang có Boss thật (**không phải Khích Nhãn Yêu**) thì **dừng toàn bộ tự chơi Uyên Khích** (cả 3 pha); sau khi hạ xong Boss mới tự động quay lại làm Uyên Khích.
- **`assets/sounds/`:** Giữ nguyên 3 mẫu tốt (`boss_jinja.wav`, `xianxia_guzheng.wav`, `loot_glisten.wav`), thay thế toàn bộ 6 mẫu còn lại bằng **âm thanh thu âm studio thật** (Mixkit, 44.1kHz 16-bit WAV có fade-out mượt):
  - `xianxia_flute.wav` (Sáo trúc thực tế), `xianxia_guqin.wav` (Đàn dây cổ phong rải âm), `xianxia_sword_bell.wav` (Kiếm ngân), `boss_belligerent.wav` (Chiêng đồng vang), `event_enharpment.wav` (Chuông sự kiện tiên hiệp), `chime_calm.wav` (Chuông gió êm dịu).

---

## [v7.31] — 2026-12-26
### Sửa triệt để lỗi Boss Real-Time xám màn hình liên tục (`0x58` cờ `0x08`), lọc Khu VIP (31–40) & tăng tốc Dash Cận chiến
- **`src/packet_decoder.py`:** Sửa `_parse_world_bosses_0x58()` đọc đúng cờ `flags & 0x08` (chèn thêm 13 byte mở rộng sau timestamp -> tổng 21 byte thay vì 8 byte). Đã xác thực khớp **1.513/1.513 gói `0x58` (0 lỗi lệch byte)** — triệt tiêu hoàn toàn lỗi 97 thẻ Boss đột ngột rớt về Khu 1 và nhấp nháy xám `ĐÃ BỊ HẠ` hàng loạt (183 lần trong 10 phút) cũng như Boss ma.
- **`src/modules/boss_radar.py`:**
  - Thêm tùy chọn **`👑 Ẩn Khu VIP (31–40)`** (mặc định **BẬT** trong `🔥 Boss → ⚙ Cài đặt & Lọc`) để loại bỏ toàn bộ Boss ở Khu Ưu Tiên (yêu cầu Mốc Nạp 1.000 Tiên Thạch) khỏi danh sách Real-Time và Top 3 Gợi ý; gắn biểu tượng `👑 K{ch}` khi người dùng chủ động bỏ ẩn.
  - Bảo toàn `hidden_boss_ids` trong `_save_filters()`.
- **`src/modules/auto_helper.py`:** Tăng tốc Dash chủ động khi đánh Boss **Cận chiến** (hạ ngưỡng xả xuống `>= 1.35` stack, tốc độ hồi ước lượng `2.0s/stack` vẫn giữ `>= 1.0` stack né Tuyệt Sát, thử cả 2 chiều dây cung `+sdir / -sdir` để không bỏ lỡ nhịp Dash khi 1 bên vướng AoE).

---

## [v7.30] — 2026-12-26
### Hệ Thống Lệch Pha Tự Nhiên Tập Trung (`🎭 Lệch pha`: `Tắt / Nhẹ / Vừa / Mạnh`, mặc định `Vừa`)
- **`src/modules/auto_helper.py`:**
  - Xây dựng **Bộ Lõi Lệch Pha Tự Nhiên (Centralized Desync Engine)** dùng chung cho toàn bộ tính năng auto trong map (hiện tại & tương lai) khi có `>= 2` acc cùng map:
    - `_desync_offset()`: tản vị trí đứng theo từng góc phần tư (`38–88px` ở mức Vừa, đổi mới sau `18–34s`) để không bao giờ đứng chồng khít 1 pixel.
    - `_desync_reaction_ready()`: lệch nhịp phản xạ (`0.3–1.35s`) cho các acc phụ khi xuất hiện mục tiêu/pha mới (Đội trưởng phản xạ ngay `0ms`).
    - `_desync_dash_ready()` / `_desync_mark_dashed()`: lệch nhịp Dash biến thiên riêng từng acc thay vì cùng Dash 1 tích tắc.
    - `_desync_claim_target()`: chia mục tiêu thông minh (không cùng lao vào 1 điểm).
  - Tích hợp sẵn vào: **Nguyên Khí Triều**, **Quy Khư Triều Tịch** (mỗi acc tự chọn 1 điểm Khư Bảo khác nhau), **Hư Không Liệt Phùng**, **Chạy bãi** (lệch điểm khởi đầu vòng chạy, lệch thời gian nán bãi & khoảng nghỉ chuyển bãi), **Theo Đội trưởng** (tản vị trí đứng quanh Đội trưởng), và **Quét Thần Thức Tảo** (dãn nhịp quét `3–7s` giữa các acc cùng map).
  - **Miễn trừ tuyệt đối `0ms` delay** cho **Né Tuyệt Sát Boss** và **Khai Khẩu Turbo `35ms`**.
- **`docs/DEV_NOTES.md`:** Bổ sung Quy tắc #4 bắt buộc mọi tính năng auto map mới sử dụng 4 hàm lõi Desync dùng chung.

---

## [v7.29] — 2026-12-26
### Nâng cấp Hệ Thống Đọc Dữ Liệu Toàn Diện 100% Read-Only (Zero-Loss WS 4 MB, HTTP `fetch/XHR`, `Action Diff`, `Unknown Opcode Profiler` & `Live State Viewer`)
- **`src/ws_hook.py` & `src/game_slot_widget.py`:**
  - Nâng trần bắt WebSocket lên **4 MB** (`MAX_BYTES = 4194304`), tự động cắt mảnh `Chunked IPC` (`128 KB/mảnh`) khi gói `> 192 KB` và ghép nguyên vẹn tại Python (kèm cảnh báo `__TUTIEN_WS_DROP__` nếu vượt 4 MB & `__TUTIEN_WS_OTHER__` nếu phát hiện kết nối WS phụ).
  - Bổ sung bộ quan sát thụ động **HTTP `fetch` & `XMLHttpRequest`** (100% chỉ đọc bằng `response.clone()`, chỉ lọc JSON/text cấu hình cùng domain game, bỏ qua hoàn toàn ảnh/âm thanh/WASM nặng).
  - Thêm hàm dùng chung `unpack_de_subpackets()`.
- **`src/app_context.py`, `src/group_grid_widget.py`, `src/main.py`:** Chuyển tiếp signal `http_resource_captured` về `WsInspectorModule` và cấp callback `_build_live_state_snapshot()` cho trình xem trạng thái sống.
- **`src/modules/ws_inspector.py`:** Đại tu tab `🔍 WS` thành 3 sub-tab gọn chuẩn Sidebar:
  1. **`📡 Ghi`:** Giữ trọn luồng ghi/xoay file 4.000 gói + thêm nút **`🎯 Soi` (Action Diff)** tự lọc 99% nhiễu nền (`0x46`/`0x09`/`0x0f`/`0x58`) & bóc thẳng `0xDE`.
  2. **`❓ Gói lạ` (`Unknown Opcode Profiler`):** Tắt mặc định (`0%` CPU lúc treo máy), khi bật tự phát hiện & lưu mẫu mọi opcode mới chưa có trong `PacketDecoder` + `📋 Copy` / `💾 Xuất`.
  3. **`🧠 Trạng thái` (`Live State & Client Cache`):** Chụp tức thì toàn bộ dữ liệu sống của nhân vật dưới dạng JSON + xem nhanh các file cấu hình Client tự lưu khử trùng trong `memory/client_cache/`.

---

## [v7.28] — 2026-12-26
### Gỡ bỏ pha tự chạy rời bãi né sóng trong Quy Khư Triều Tịch
- **`src/modules/auto_helper.py`:** Bỏ hoàn toàn nhánh `t_phase == "leave"` (chạy + Dash rời khỏi bãi khi báo triều sắp lên) theo yêu cầu người dùng vì sát thương sóng rất thấp và hành động tự chạy ra ngoài bán kính bãi trông giống bot; giữ nguyên pha đào 4/4 Khư Bảo và pha đánh Hải Thú / Triều Thú Vương.

---

## [v7.27] — 2026-12-26
### Nâng tốc độ vào `⚡ Khai Khẩu` lên chế độ Turbo `35ms` (nhanh hơn spam click hộp thoại)
- **`src/modules/auto_helper.py`:**
  - Thêm bộ đếm Turbo `_kk_burst_timer` (`35ms` ≈ 28.5 gói/giây, gấp ~5.7 lần nhịp `200ms` cũ), chỉ chạy trong đúng `~2 giây` vàng trước/lúc khe mở và **tự dừng ngay (`< 35ms`)** khi `map_id` đổi (đã vào trong khe) hoặc có `owner`.
  - Theo dõi mốc mở khe chính xác theo từng giây đếm ngược (`open_est_ts`), kích hoạt pre-fire sớm từ `rem_sec <= 2` (`<= 1.85s`) ngay khi nhân vật đã vào tầm cổng `<= 220px` (không phải chờ đứng hẳn `<= 55px`).
  - Tại đúng khoảnh khắc `RECV 0x7b` chuyển `phase 1 -> 2` (hoặc vừa gỡ Phong Ấn): bắn **`SEND 0x12` tức thì `< 1ms` bỏ qua mọi cooldown**, đi thẳng qua WebSocket trước cả khi game kịp vẽ hộp thoại xác nhận cho người khác bấm!

---

## [v7.26] — 2026-12-26
### Chặn triệt để nhiễu `boss_killed` khác map làm mất Top 3 Boss gợi ý & hiển thị trung thực máu từng Khu (`0x58` + `0x49`)
- **`src/main.py` & `src/modules/boss_radar.py`:**
  - **Lọc `boss_killed` (`RECV 0x5a`) theo đúng bản đồ hiện tại:** Chỉ kích hoạt `handle_boss_killed()` và `trigger_post_kill_suggestions()` khi tên Boss vừa chết khớp với Boss đang có mặt trên `map_id` của nhân vật đó (chặn hoàn toàn thông báo toàn server từ map khác làm nhả bám Boss hoặc nhảy/mất gợi ý).
  - **Khóa bảo vệ Top 3 Boss gợi ý:** `clear_post_kill_suggestions()` chỉ xả gợi ý khi **Đội trưởng** thực sự chạm vào Boss tiếp theo (sau tối thiểu `4.0s` kể từ lúc hạ Boss hoặc đã chuyển sang `(map_id, channel)` mới; bỏ qua acc phụ và gói `0x4c` rơi rớt `0.1–0.3s`). Nếu 1 trong 3 Boss gợi ý bị người khác hạ trước, tự động bù ứng viên sống kế tiếp để bảng gợi ý không bị trống.
- **`src/packet_decoder.py` & `src/modules/boss_radar.py`:**
  - **Hiển thị trung thực HP đa khu & hòa trộn máu thật `0x49`:** Thêm cờ `LiveBossState.shared_hp` khi gói `0x58` có `> 1` khu cùng sống → thẻ Boss hiển thị rõ **`Sống · Thấp nhất map: X%`** (thanh xanh dương dịu) thay vì gây nhầm lẫn với máu riêng của khu đó. Ngay khi bất kỳ acc nào đứng đúng `(map_id, channel)`, hàm `update_exact_boss_hp()` lập tức nạp máu thật từ `RECV 0x49` (TTL `15s`) và chuyển thanh máu sang hiển thị chính xác `X% · hp/max_hp`.

---

## [v7.25] — 2026-12-26
### Tách âm thanh Tiên Hiệp riêng cho từng loại thông báo (thay toàn bộ `Beep` Windows)
- **`src/modules/boss_radar.py`:** Thêm `play_sfx_profile()` & `play_sfx()` + `profile_override` cho `_trigger_alert()`.
- **`src/modules/auto_helper.py` & `src/main.py`:** Thêm dropdown chọn âm thanh riêng + nút nghe thử `🔊` cho **Sự kiện Thượng Giới** (mặc định: **🎋 Sáo Trúc Tiên Hiệp**), tách độc lập khỏi chuông Boss.
- **`src/main.py`, `src/overview_widget.py`, `src/modules/reforge_helper.py`, `src/modules/fishing_helper.py`:**
  - **Canh Chợ:** **🪕 Đàn Tranh Cổ Phong** (`xianxia_guzheng`).
  - **Nổ Hũ / Jackpot & Tẩy Luyện trúng Cấp 5:** **✨ Ngọc Bội Trong Trẻo** (`loot_glisten`).
  - **Câu cá Mini-game:** **🔔 Chuông Gió Nhẹ** (`chime_calm`).

---

## [v7.24] — 2026-12-26
### Thông báo ngay lên Tin Nhanh khi ăn Khai Khẩu thành công & bổ sung tên sự kiện `0x14` (`Hư Thiên Khích`)
- **`src/modules/auto_helper.py`:** Trong `handle_khai_khau_rifts()`, ngay khi `RECV 0x7b` trả `owner` khớp với tên nhân vật của mình (`< 1s` sau khi bước vào khe) → đẩy ngay thông báo **`🏆 KHAI KHẨU THÀNH CÔNG (×2 quà)!`** lên **Tin Nhanh**, **Log** và **Toast vàng** (khử trùng theo `eid`).
- **`src/packet_decoder.py` & `src/modules/auto_helper.py`:** Cập nhật tên sự kiện Thượng Giới `0x14` = **`Hư Thiên Khích`** (xác thực từ gói `#3460` trong `ws_Megumi_G1S1_20261226_010853.json`).

---

## [v7.23] — 2026-12-26
### Sửa lỗi gọi sai tên/tham số hàm `NavGridManager` trong luồng chạy tới khe nứt `⚡ Khai Khẩu`
- **`src/modules/auto_helper.py`:** Sửa lời gọi `self._nav_grid.record_wall_contact(...)` đủ 8 tham số `(map_id, prev_x, prev_y, fx, fy, True, ux, uy)` và đổi `find_path(...)` thành đúng tên hàm `find_next_waypoint(...)`.

---

## [v7.22] — 2026-12-25
### Thêm nhóm Boss Thượng Giới vào `🎁 Lượt Boss`, chỉnh lý trình bày & thêm chức năng Ẩn Boss khỏi List Boss
- **`src/modules/boss_radar.py`:**
  - Tách riêng nhóm **`⚡ BOSS THƯỢNG GIỚI`** lên đầu bảng `🎁 Lượt Boss` với đầy đủ 6 Boss Thượng Giới (`1040..1045`), `Huyết Anh Lão Tổ`, `Tử Tiêu Tinh Long` & Boss Tiên Ma (`1090..1099`), kèm tooltip Map chi tiết.
  - Chỉnh lý trình bày bảng `🎁 Lượt Boss`: rút gọn cột `Cấp` (`NA Sơ`, `KD VM`, `TC Hậu`, `LK`) để cột tên Boss rộng thoáng hơn, phân 3 màu nền tiêu đề nhóm rõ ràng (`⚡ Thượng Giới` vàng, `🌟 Lang Thang` cam, `🗺 Bản Đồ` xanh).
  - Thêm chức năng **Ẩn Boss khỏi List Boss** (`hidden_boss_ids`): bấm nút **`🙈 Ẩn`** hoặc **chuột phải** lên dòng Boss để ẩn/hiện lại (lọc sạch khỏi cả `🎁 Lượt Boss` lẫn `🔴 Boss Real-Time`), kèm checkbox `Ẩn` để xem lại & bỏ ẩn bất cứ lúc nào.

---

## [v7.21] — 2026-12-25
### Hiển thị đầy đủ từng Khu còn sống của mỗi Boss trong tab Real-Time & sửa lệch bitmask pha 2
- **`src/packet_decoder.py`:**
  - Nâng cấp giải mã phần đuôi bitmask Khu của `RECV 0x58` bằng cách quét ngược `count` varint từ cuối gói — miễn nhiễm 100% với các byte phụ khi Boss vào pha 2 / nổi giận (sửa lỗi rớt về `Khu 6` ở gói `#15`, `#914`).
  - Tự động tách mỗi Boss thành **từng thẻ `LiveBossState` riêng cho từng Khu còn sống** (vd `Khu 1, 8, 16, 17, 22, 32` thành 6 thẻ riêng có nút `⚡ K{ch}` bay thẳng từng khu; khi khu nào chết sẽ chỉ thẻ của đúng khu đó chuyển xám `0.0%` trong 3 giây rồi biến mất).
- **`src/modules/boss_radar.py`:** Khử trùng chuông báo theo `(boss_id, map_id)` để khi tách nhiều khu vẫn chỉ đổ chuông 1 lần cho mỗi con Boss.

---

## [v7.20] — 2026-12-25
### Hiệu ứng giữ thẻ Boss xám 0% HP trong 3 giây khi Boss bị hạ
- **`src/modules/boss_radar.py`:**
  - Khi Boss biến mất khỏi `RECV 0x58` (bị hạ), thẻ Boss không biến mất đột ngột nữa mà chuyển sang **trạng thái xám toàn bộ (icon grayscale + thanh máu `💀 0.0% · ĐÃ BỊ HẠ` + nút `💀 Đã hạ`) trong đúng `3 giây`** rồi mới tự gỡ bỏ; đồng thời loại ngay khỏi danh sách Top 3 gợi ý & số đếm Boss sống.

---

## [v7.19] — 2026-12-25
### Đại nâng cấp Boss Radar Real-Time, Đánh Boss chủ động, Tele thẳng đúng Khu, Căn Cơ, Nổ Hũ Chợ & Âm thanh Tiên Hiệp
- **`src/packet_decoder.py`:**
  - Giải mã chính xác **bitmask Khu thực tế** cuối gói `RECV 0x58` (`LiveBossState.channels`, khớp 100% `[6, 10, 20, 23, 27, 32]`).
  - Bắt gói **`boss.echo.appear`** (`RECV 0x5a`) kèm đúng tên Boss, Map ngẫu nhiên & danh sách Khu.
  - Giải mã **`% Tu Vi` & `Cấp / % Căn Cơ`** realtime từ `0x44[33]` & `0x5e` (`CharacterState.tu_vi_pct`, `can_co_tier`, `can_co_pct`).
  - Thêm cơ chế **tự học tên vật phẩm** (`learn_item_name` → `memory/learned_names.json`) để xóa dần hiển thị `#12345`.
- **`src/modules/auto_helper.py`:**
  - Nâng cấp đánh Boss sang **di chuyển vòng quanh liên tục + Dash chủ động (`~1.25s/lần`)**, giữ nguyên ưu tiên tuyệt đối Né Tuyệt Sát → Né AoE đỏ.
  - Dịch chuyển thẳng **1 gói đúng Khu (`11 <map_id> <ch-1> 02`, không dính debuff 60s)** cho cả Theo Đội trưởng (khi khác map) lẫn nút `⚡ Tele` Boss Real-Time (`teleport_boss_party`).
  - Chỉ kéo theo những **thành viên có tham gia đánh con Boss vừa hạ**; nếu thành viên đó đang tử vong thì tự gửi Về thành (`0x0e 00`) trước rồi tự tele sang Boss mới sau `2.2s`.
  - Gỡ bỏ hoàn toàn phần **sát thương Tranh Phong Bang**, lọc bỏ **trang bị thường** khỏi quà Boss và tự mở gom quà nếu acc phụ nhận thưởng trực tiếp từ Boss.
- **`src/modules/boss_radar.py` & `assets/sounds/`:**
  - Bổ sung 4 hiệu ứng âm thanh Tiên Hiệp chất lượng cao: **🎋 Sáo Trúc**, **🪕 Đàn Tranh**, **🎼 Cổ Cầm**, **⚔ Kiếm Ngân & Chuông Cổ**.
  - Sắp xếp Boss Real-Time theo **Boss đang mất máu (`<100%`) xếp trên theo Cấp độ cao → thấp rồi `%` máu thấp trước**; Boss `100%` đẩy xuống dưới.
  - Thêm chế độ **Top 3 Boss gợi ý nổi bật** (viền vàng rực, badge `⭐#1..3`, nút vàng) ngay sau khi hạ Boss theo thứ tự: *Còn lượt → Trống → Cấp cao → Thượng Giới → Cùng khu*; tự thả khi chạm Boss tiếp theo.
- **`src/modules/market_scanner.py`:** Thêm **Nổ Hũ động theo giá Chợ** (mặc định **`≥ 100.000 LT`**, có ô chỉnh, loại trừ hoàn toàn trang bị).
- **`src/game_slot_widget.py`, `src/log_panel.py`, `src/main.py`:**
  - Hiển thị **`TV % · CC tầng/10 (%)`** ngay kế tên nhân vật trên thanh tiêu đề cửa sổ.
  - Tự báo gọn Boss còn sống (`Máu + Lượt còn lại`) mỗi khi đổi Map hoặc đổi Khu.
  - Phân màu badge theo loại thông báo & màu riêng cố định cho từng tên nhân vật trong khung Log.

---

## [v7.18] — 2026-12-25
### Gia cố Tự Tẩy Luyện chống lệch gói khi server delay cao (`0x62` → `0x5e` & chỉnh nhịp giãn)
- **`src/modules/reforge_helper.py`:**
  - Khóa cứng thứ tự **`SEND 15 89 04` → `RECV 0x62 (ok=True)` → `RECV 0x5e`**: mọi gói `0x5e` đồng bộ cũ bay về trước `0x62` đều bị bỏ qua, tuyệt đối không đọc nhầm kết quả cũ khi server lag.
  - Thêm ô chỉnh **`Nhịp giãn mỗi viên` (`500–3000 ms`, mặc định `900 ms` + ngẫu nhiên `0–300 ms`)** giúp tránh chạm giới hạn gửi gói `0x5e` của server.
  - Nâng timeout chờ `0x5e` khi server lag lên `7s` (quá `7s` vẫn dừng an toàn, không bắn mù).

---

## [v7.17] — 2026-12-25
### Nâng cấp tổng thể 6 hạng mục (Chạy bãi, Phù Khế Ước, Khai Khẩu A*, Chuông Thượng Giới, Câu cá, Boss Radar & Backoff)
- **`src/modules/auto_helper.py`:**
  - **Chạy bãi:** Mở rộng `Rời bãi` thành **`Bỏ qua (lướt)` (`-1`) + `≤ 1..5 quái` + `0 quái (sạch)`** (gộp gọn với chế độ Lướt liên tục để không còn chồng chéo), thêm SpinBox **`Tối đa (5–30s)`** (mặc định `12s`), nút **`⇄ Đảo chiều`** đảo ngược thứ tự điểm, và sửa lỗi **Chép tuyến** quên chép `fly_by` / `max_wait_sec`.
  - **Bắt Linh Thú:** Thêm tùy chọn **`📜 Dùng phù`** (`Thượng → Trung → Hạ` | `Hạ → Trung → Thượng` | `Thông minh: Thần=Thượng, còn lại Trung/Hạ`).
  - **Khai Khẩu:** Tích hợp `NavGrid A*` + trượt mép tường `±85°` khi bị kẹt vách trên đường chạy tới khe nứt.
  - **Chuông riêng Thượng Giới:** Thêm checkbox `🔔 Chuông riêng Thượng Giới` độc lập với công tắc tắt chuông Boss.
  - **Cảnh báo cạn thuốc:** Đẩy thêm **Tin Nhanh** + **Toast đỏ** khi nhận `out_of_potion`.
- **`src/modules/boss_radar.py` & `src/main.py`:**
  - Thêm tham số `force_sound` cho `_trigger_alert()` để Thượng Giới đổ chuông độc lập theo `chk_tg_sound`.
  - Đổi checkbox `Đã đánh` ở tab `🎁 Lượt Boss` thành bộ lọc **`Tất cả / Còn lượt / Đã đánh / Hết lượt`**.
- **`src/modules/fishing_helper.py`:** Tự dừng phiên câu & nhả khóa `is_fishing_active` sau `60s` không có phản hồi câu từ server (hết tinh lực/mồi) để acc tự quay lại đánh Boss/Sự kiện.
- **`src/game_slot_widget.py`:** Chuẩn hóa backoff tự đăng nhập khi bảo trì dài (`15s → 30s → 60s → 120s`) và giãn nhịp Watchdog treo đêm lên `120s` khi thử lại từ lần 3.

---

## [v7.16] — 2026-12-25
### Sửa triệt để lỗi tự ném Phù Khế Ước bị kẹt ở Phù Thượng khi đã hết
- **`src/modules/auto_helper.py`:**
  - Sửa `_pick_beast_talisman_id()` đọc đúng cấu trúc `List[dict]` từ cả **Túi Chuyên Dụng (`ch.specialty_inventory`, nơi chứa `8400/8401/8402`)** lẫn **Túi đồ (`ch.inventory`)** thay vì kiểm tra nhầm `isinstance(inv, dict)`.
  - Tự động chọn đúng loại còn số lượng (`qty > 0`) theo thứ tự **Thượng (`8402`) → Trung (`8401`) → Hạ (`8400`)**; khi hết Thượng lập tức chuyển sang Trung, hết Trung lập tức chuyển sang Hạ, và chỉ tạm dừng khi cả 3 loại đều về `0`.
- **`src/packet_decoder.py`:** Mở rộng nhận diện thông báo hết/thiếu phù khế ước từ `RECV 0x51`.

---

## [v7.15] — 2026-12-25
### Bỏ Sticker Tag Thượng Giới, thêm Công tắc tổng Farm quái / Chạy bãi & Danh sách quản lý Sự kiện Thượng Giới
- **`src/main.py`:**
  - Gỡ bỏ `push_sticker_tag` cho thông báo sự kiện Thượng Giới (giữ Toast, thông báo Windows, chuông nhẹ, Tin Nhanh & Log).
  - Thêm nút công tắc tổng **`🗡 Farm`** trên thanh công cụ trên cùng, đồng bộ 2 chiều với công tắc tổng trong tab Auto.
- **`src/modules/auto_helper.py` & `src/packet_decoder.py`:**
  - Thêm công tắc tổng **`🗡 Tổng: Farm quái / Chạy bãi`** (`farm_master_enabled`) chi phối cả 2 chế độ **Farm quái** và **Chạy bãi**; tắt là dừng ngay & nhả phím di chuyển mà vẫn giữ nguyên tick từng ô.
  - Thêm mục **⚡ Sự kiện Thượng Giới (Thông báo sớm)** trong `🤖 Auto → ⚙ Cài đặt`: tự động quét và thêm mọi mã sự kiện mới (`RECV 0x7b` trên map `41..46`), cho phép **nháy đúp sửa tên sự kiện** theo ý muốn (dùng luôn tên tùy chỉnh khi báo) và **tick Mute** (hoặc `🔇 Mute hết` / `🔔 Bật hết`) để tắt thông báo từng sự kiện.

---

## [v7.14] — 2026-12-25
### Sửa triệt để lỗi `⚡ Khai Khẩu` bị lệch kênh trên Thượng Giới (`Bắc Cung Chìm`, `Tây Sọ Thần`...) & chờ gỡ Phong ấn
- **`src/packet_decoder.py`:**
  - Sửa nguyên nhân gốc làm `⚡ Khai Khẩu` bỏ qua `Vạn Yêu Khích` (`etype=0x15`, `Bắc Cung Chìm`, Map 44): trên các bản đồ Thượng Giới (`41..46`), trường `ch_z` trong `RECV 0x7b` là **chỉ số tiểu khu / điểm spawn (`spot_idx`)** (vd `Bắc Cung Chìm = 1`, `Tây Sọ Thần = 2`, `Vạn Yêu Linh Sơn = 4`) chứ không phải kênh, khiến bộ giải mã báo nhầm `Khu 2/3/5` trong khi toàn bộ nhân vật ở `Khu 1` và bị bộ lọc kênh từ chối. Nay ép `ev_channel = 0` cho toàn bộ map Thượng Giới (`41..46`) ở cả `khai_khau_rifts` lẫn `thuong_gioi_upcoming`.
  - Cập nhật đúng tên `0x15` = `"Vạn Yêu Khích"` (xác thực từ gói `Bước vào Vạn Yêu Khích (Linh Vực · Thủy)`).
- **`src/modules/auto_helper.py`:**
  - Chặn spam `SEND 0x12` khi khe `phase=2` vẫn đang còn `"Phong ấn"` (vd `Huyết Hải Khích` còn `12/12 hộ khe`), chỉ bắt đầu đếm `phase2_ts` và bắn tức thì `<5ms` ngay khoảnh khắc gỡ phong ấn / mở cổng.
  - Nới tầm bắn tức thì từ `160px` lên `220px` để không bỏ lỡ nếu nhân vật đứng hơi lệch tâm khe.

---

## [v7.13] — 2026-12-24
### Thêm thông báo sớm cho toàn bộ sự kiện Thượng Giới sắp diễn ra (`phase=1`)
- **`src/packet_decoder.py`:** Giải mã tất cả sự kiện `phase=1` (đang đếm ngược trước khi mở) thuộc 6 bản đồ Thượng Giới (`41..46`: Phù Không Quần Đảo, Thần Hài Cốt Nguyên, Hư Không Liệt Cốc, Quy Khư Hải Nhãn, Vạn Yêu Linh Sơn, Thái Hư Tinh Hà) trong `RECV 0x7b` (`thuong_gioi_upcoming`), gồm cả Huyết Hải Khích (`0x13`), Quy Khư Khích (`0x15`), Lôi Vân, Liệt Phùng, Nguyên Khí Triều, Quy Khư Triều Tịch, Uyên Khích, Cổ Phủ, Linh Vực...
- **`src/main.py`:** Thêm `_notify_thuong_gioi_upcoming()` — mỗi sự kiện sắp mở tự động phát **1 lần duy nhất** (chống spam theo `eid` trong `300s`) gồm: **Toast nổi**, **Thông báo Windows** (hiện kể cả khi thu nhỏ tool), **chuông nhẹ 1 nhịp**, **Sticker Tag** và **Tin Nhanh** với đầy đủ tên sự kiện, Map, Khu, số giây đếm ngược và tọa độ `(tx, ty)`.

---

## [v7.12] — 2026-12-24
### Sửa lỗi giật qua lại dọc vách tường khi nhân vật bị kéo lệch khỏi tuyến Chạy bãi (vd sau khi bắt thú)
- **`src/modules/auto_helper.py`:**
  - Sửa lỗi lách tường bị đảo hướng liên tục (`±60°` mỗi `0.85s` gây giật trái-phải dọc vách `y=2893` và lên-xuống dọc vách `x=4180`): đổi sang **trượt hẳn dọc mép tường `±85°` trong `1.6s`**, chỉ đảo hướng khi hướng trượt hiện tại bị chặn, kết hợp nâng `NavGrid A*` `max_nodes=1500` và tự tìm điểm tuyến gần nhất có đường thông thoáng (`has_line_of_sight`) nếu bị kẹt sau vách đá.
  - Tắt jitter ngẫu nhiên (`±62px`) đối với các tuyến nhiều điểm (`>= 10` điểm ghi từ `🔴 Ghi tuyến`) để nhân vật bám chính xác 100% lòng đường sạch đã ghi.

---

## [v7.11] — 2026-12-24
### Sửa lỗi `⚡ Khai Khẩu` bỏ sót khe nứt `etype=0x15` (Bắc Cung Chìm / Quy Khư Hải Nhãn) và mọi loại Khích khác
- **`src/packet_decoder.py`:**
  - Mở rộng bộ giải mã `khai_khau_rifts` từ danh sách cứng `(0x01, 0x05, 0x13)` sang **mọi sự kiện cổng/khe nứt/cổ phủ** (`etype not in {0x02, 0x03, 0x09, 0x0A, 0x0C, 0x0D, 0x0E, 0x11, 0x16}`) có `phase in (1, 2)` và tọa độ `(tx, ty)` — bắt trọn `etype=0x15` (`eid=68`, `portal_eid=1000068`) trên `ws_Megumi_G1S1_20261224_214726.json` cũng như toàn bộ các loại Khích/Linh Vực mới của Thượng Giới.

---

## [v7.10] — 2026-12-24
### Nâng cấp tự bắt Linh Thú dùng đầy đủ cả 3 loại Phù Khế Ước (Thượng / Trung / Hạ)
- **`src/modules/auto_helper.py`:**
  - Bỏ gắn cứng `8400` (`Khế Ước Phù Hạ`); tự động chọn theo thứ tự ưu tiên **Thượng (`8402`) → Trung (`8401`) → Hạ (`8400`)** dựa trên tồn kho túi (`ch.inventory`) và tự chuyển ngay sang loại phù kế tiếp khi server báo hết 1 loại (chỉ tạm dừng bắt thú khi đã hết sạch cả 3 loại).

---

## [v7.09] — 2026-12-24
### Sửa dứt điểm lỗi giật tới lui tại điểm khép vòng Chạy bãi (cắt đuôi chạy lố + bỏ lực đẩy ngược Truyền Tống Trận khi chạy WASD)
- **Tự động khép vòng & cắt đuôi chạy lố trong `🔴 Ghi tuyến` (`src/modules/auto_helper.py`):**
  - Khi đang ghi tuyến đã đủ `>= 5` điểm và nhân vật quay lại sát Điểm A (`<= 300px`), tool **tự động khép vòng & lưu ngay** (và tự cắt phần đuôi chạy lố qua Điểm A nếu bấm dừng muộn), loại bỏ hoàn toàn cảnh quay đầu 180° ở điểm nối cuối vòng (như `P41/P42` chạy lố `967px` qua `P00` ở Map 43).
- **Bỏ lực đẩy ngược quanh Truyền Tống Trận trong `_steer_avoid_portals()` (`src/modules/auto_helper.py`):**
  - Chạy bằng WASD đi ngang Truyền Tống Trận không mở World Map (chỉ click chuột mới mở — vẫn giữ `_is_ground_click_near_tele_pad()` cho Farm quái). Bỏ lực đẩy `185px` quanh `tele_pad` giúp loại bỏ hoàn toàn hiện tượng bị đẩy bật tới lui tại `(4640, 800)` ở Hư Không Liệt Cốc.
- **Dọn sẵn tuyến Map 43 của Megumi (`memory/farm_routes.json`):** Cắt bỏ 2 điểm chạy lố `P41/P42` để vòng khép mượt ngay lập tức.

---

## [v7.08] — 2026-12-24
### Sửa lỗi menu thả xuống của `QComboBox` bị trong suốt nhìn xuyên chữ bên dưới
- **`src/ui_theme.py`:**
  - Bổ sung nền đặc (`BG_CARD`) cho `QComboBox QAbstractItemView::item` / `QListView::item` (hover/selected) và ép `setAutoFillBackground(True)` + `WA_TranslucentBackground=False` + `QPalette` nền tối đặc cho cả `view`, `viewport` lẫn `QComboBoxPrivateContainer` của toàn bộ `QComboBox` trong ứng dụng (khắc phục lỗi trong suốt trên Qt 6.8 Windows).

---

## [v7.07] — 2026-12-24
### Đại tu Chạy bãi chuẩn mượt 100% phím nền (`WASD + Dash` liên tục, không click chuột), thêm `🔴 Ghi tuyến` 1 vòng mẫu & Bảng `EXP / giờ`
- **Chạy bãi 100% phím nền — KHÔNG click chuột, KHÔNG chiếm chuột (`src/modules/auto_helper.py`):**
  - Bỏ hoàn toàn `click_ground_offset_bg` trong `Chạy bãi` → **0% nguy cơ click nhầm** UI, Minimap, Truyền Tống Trận, NPC hay vật thể.
  - Thêm chế độ **`🏃 Lướt liên tục (không dừng)`** (mặc định BẬT) + **Pure Pursuit bo cua mượt**: tự trộn hướng điểm kế tiếp khi `<= 320px` và chuyển điểm ngay ở `<= 220px` không dừng khựng.
  - **Dash liên tục (`Shift` nền mỗi `1.15s`)** để giữ tốc độ `~800 px/s` và tối đa buff **Thiên Lý Hành Vân**, kèm khóa cấm Dash vào tường, Truyền Tống Trận (`<= 210px`) và toàn bộ Cổng chuyển map (`doors` nạp sẵn của tất cả 36 map từ `wiki__data__world.json`).
- **Thêm nút `🔴 Ghi tuyến` tự động học 1 vòng chạy mẫu (`src/modules/auto_helper.py`):**
  - Bấm `🔴 Ghi tuyến`, chạy tay 1 vòng mượt rồi bấm `⏹ Dừng` → tool tự lấy mẫu các điểm sạch cách nhau `>= 320px` (tự lọc điểm gần cổng/truyền tống trận) thành tuyến khép kín.
- **Thêm Bảng đo `EXP / giờ` (Tu Vi / giờ) realtime (`src/modules/auto_helper.py`):**
  - Bảng `Acc | TG | Tu Vi + | EXP/h` cập nhật mỗi `2s` theo cửa sổ trượt `5 phút` gần nhất + nút `↺ Reset` để đo hiệu suất từng sơ đồ chạy bãi.

---

## [v7.06] — 2026-12-24
### Thêm chức năng độc lập `⚡ Khai Khẩu` (canh sẵn & vào khe nứt đầu tiên ăn ×2 quà) — thay thế nút `🔄 Về Boss`
- **Giải mã khe nứt đếm ngược từ `RECV 0x7b` (`src/packet_decoder.py`, `src/main.py`):**
  - Giải mã đầy đủ mọi sự kiện vào khe nứt/cổ phủ (`etype=0x01` Linh Vực, `0x05` Cổ Phủ, `0x13` Huyết Hải Khích) ở cả `phase=1` (đếm ngược trước khi mở) lẫn `phase=2` (vừa mở), tính sẵn tọa độ pixel `(tx×64+32, ty×64+32)` và `portal_eid = 1_000_000 + eid`.
- **Nút riêng `⚡ Khai` trên từng nhân vật (`src/modules/auto_helper.py`):**
  - Gỡ bỏ chức năng `🔄 Về Boss` (`return_boss`) và đặt nút độc lập **`⚡ Khai`** (`auto_khai_khau`) vào đúng vị trí đó trên thẻ nhân vật `SlotAutoCard`.
  - **Chỉ canh các sự kiện đếm ngược (`phase=1`):** Tự động bỏ qua 100% các khe đã mở sẵn (`phase=2`) trước khi nhân vật vào map (đã bị khai khẩu).
  - **Canh sẵn & bắn lệnh siêu tốc:** Tự chạy (kèm Dash) tới đúng tâm khe nứt (`<= 55px`) trước khi mở, đón đầu khi `rem_sec <= 1s` và bắn tức thì `SEND 0x12 + zigzag(1_000_000 + eid)` (`< 5ms`) ngay khoảnh khắc `phase: 1 → 2` (nhịp `200ms`, tự dừng ngay khi vào được bản đồ bên trong).

---

## [v7.05] — 2026-12-24
### Sửa triệt để lỗi cắt xén/ẩn nội dung UI khi thiếu không gian ngang trên toàn bộ 7 module
- **Không bao giờ ẩn mù thanh cuộn ngang khi nội dung tràn (`src/ui_theme.py`):**
  - Chuyển `QScrollArea` trong `enforce_no_horizontal_scroll()` từ `ScrollBarAlwaysOff` sang **`ScrollBarAsNeeded`** làm lưới an toàn, tự bật `setWordWrap(True)` cho mọi `QLabel` bên trong và giảm `minimumContentsLength` của `QComboBox` xuống `4` để không ép phình khung.
- **Mở rộng ngăn Sidebar thoáng hơn (`src/sidebar_widget.py`, `src/main.py`):**
  - Tăng chiều rộng tối thiểu Sidebar từ `332px` → **`368px`** (mặc định `376px`, kéo giãn tối đa `560px`), giúp khung nội dung module tăng từ `258px` lên **`294–302px`**.
- **Sắp xếp lại bố cục nội bộ toàn bộ 7 module để đạt `0` cắt xén/tràn ngang thực tế:**
  - `src/modules/auto_helper.py`: Gọn lại `SlotAutoCard`, 3 công tắc tổng, và tab `⚙ Cài đặt` (Chạy bãi + Danh sách tin cậy) từ `529px` xuống `< 274px`.
  - `src/modules/boss_radar.py`: Gọn nhãn các mục lọc Boss (từ `815px` xuống `< 270px`, giữ đầy đủ lịch giờ chi tiết trong Tooltip).
  - `src/modules/tien_khu_compass.py`: Đổi lưới bộ lọc từ 3 cột chật sang **2 cột thoáng** (`4×2`).
  - `src/modules/market_scanner.py`: Đổi hàng chọn nhanh sang lưới **2 cột**, tách `Giữ tối thiểu (LT)` xuống hàng riêng, gọn 3 nút lọc (`🔥 Cầu` / `💰 Chênh` / `⚡ Vol`).
  - `src/modules/fishing_helper.py`, `src/modules/ws_inspector.py`: Rút gọn nhãn checkbox/nút bị cắt chữ, giữ đầy đủ mô tả trong Tooltip.

---

## [v7.04] — 2026-12-24
### Chống bấm nhầm Truyền Tống Trận gây mở World Map & tự động bấm `Esc` đóng bản đồ nếu lỡ mở nhầm
- **Nạp toàn bộ tọa độ Truyền Tống Trận (`tele`) từ dữ liệu bản đồ (`src/modules/auto_helper.py`):**
  - Đọc `tele` (`x*64+32, y*64+32`) của tất cả map từ `memory/encyclopedia/data/wiki__data__world.json` (xác minh khớp từng pixel với `ws_Megumi_G1S1_20261224_152846.json` tại `(4320, 2016)` của Thái Hư Tinh Hà).
- **Chặn Ground Click & tự lái vòng tránh Truyền Tống Trận (`src/modules/auto_helper.py`):**
  - Khi nhân vật ở gần Truyền Tống Trận (`<= 300px`) hoặc tia Ground Click dự kiến rơi trong bán kính `220px` quanh Truyền Tống Trận → **tự chuyển sang WASD** kết hợp lái vòng tránh tâm Truyền Tống Trận (`185px`) trong `_steer_avoid_portals()`, không bao giờ click trúng hay giẫm lên tâm mở World Map.
- **Fail-safe tự đóng World Map nếu lỡ mở nhầm (`src/modules/auto_helper.py`):**
  - Nếu nhân vật đứng khựng trong bán kính `240px` quanh Truyền Tống Trận (dấu hiệu đặc trưng khi World Map vừa bung lên chặn Ground Click), tool tự bấm **`Escape`** (`tap_escape_bg()`) để đóng bản đồ ngay và chuyển sang WASD thoát ra khỏi vùng Truyền Tống Trận.

---

## [v7.03] — 2026-12-24
### Sửa triệt để lỗi khựng nhân vật, quay đầu & đâm tường trong chế độ Chạy bãi theo tuyến
- **Loại bỏ khựng & giật quay đầu (`src/game_slot_widget.py`, `src/modules/auto_helper.py`):**
  - Mở rộng nhẹ hộp Ground Click an toàn từ `[0.38..0.62] × [0.34..0.64]` → **`[0.34..0.66] × [0.335..0.645]`** (tầm vươn `190–240px`, vẫn giữ đệm an toàn khỏi toàn bộ HUD & Minimap).
  - Rút nhịp nối Ground Click của Chạy bãi từ `0.42–0.52s` xuống **`0.16–0.22s`** để lệnh click mới nối gối trước khi nhân vật chạm đích cũ — giữ tốc độ chạy liền mạch, không bị khựng cho `AC=ON` kéo quay đầu 180°.
- **Học tường tức thì, lách góc `±65°` & chặn Dash vào tường (`src/modules/auto_helper.py`):**
  - Rút thời gian phát hiện chạm tường từ `1.45s` xuống **`0.48s`**, lập tức gọi `self._nav_grid.record_wall_contact(...)` để lưu ô tường vào `NavGrid` cho các vòng sau, đồng thời tự lách góc `±65°` (`0.95s`) trượt qua vách.
  - Kích hoạt `NavGrid A*` cho **cả Ground Click lẫn WASD** khi đường thẳng tới điểm kế tiếp bị vách chắn.
  - Cấm Dash khi đang lách góc hoặc trong `2.5s` sau khi vừa chạm tường.

---

## [v7.02] — 2026-12-24
### Sửa lỗi Chạy bãi đè ưu tiên lên Bia Truyền Thừa & đảm bảo mọi hoạt động trong map luôn ưu tiên hơn Chạy bãi (tự quay lại sau khi xong)
- **Vá lỗi lệch kênh `RECV 0x7b` khiến Bia Truyền Thừa bị bỏ qua (`src/modules/auto_helper.py`):**
  - Xác minh trên `ws_Megumi_G1S1_20261224_142111.json`: Megumi ở `Quy Khư Hải Nhãn` Khu `1` nhưng gói `0x7b` gửi Bia `#486` (`v=1, tx=61, ty=14`) kèm `channel=3`, làm bộ lọc `b_ch != ch_lv.channel` bỏ qua Bia và để **Chạy bãi** kéo nhân vật đi ngược về Điểm A.
  - Đã sửa `handle_truyen_thua_bia` & `Ưu tiên 1b-bia`: không bao giờ bỏ qua Bia nhận trực tiếp trên socket của chính nhân vật (`src_slot == slot_key`), đồng thời mở rộng tầm ưu tiên Bia ra toàn map (`8000px`) và đối chiếu đã giải theo `(map_id, eid)`.
- **Nhường ưu tiên tuyệt đối cho mọi hoạt động trong map & tự động quay lại Chạy bãi (`src/modules/auto_helper.py`):**
  - Thêm `_yield_farm_to_activity()` cho toàn bộ hoạt động trong map (Vận `0x5c`, Bắt thú, Rương Uyên, Bia Truyền Thừa, Lôi Vân, Nguyên Khí Triều, Uyên Khích, Quy Khư Triều Tịch, Hư Không Liệt Phùng, Nhặt đồ sau Boss): khóa Ground Click của Chạy bãi, tự hủy bước chạy Ground Click còn dư của Unity khi cần đứng yên, và đánh dấu `_route_interrupted`.
  - Ngay khi hoạt động trong map hoàn thành, **Chạy bãi** tự động định vị lại điểm gần nhất trên tuyến và quay lại chạy vòng mượt mà.

---

## [v7.01] — 2026-12-24
### Tổng rà soát & tối ưu toàn bộ mã nguồn (P0 + P1 + P2): Vá lỗi đóng app/đổi slot, đệm I/O log, dọn 789 MB capture & xóa code chết
- **P0 — Vá lỗi thực tế & đồng bộ trạng thái:**
  - `src/main.py`: Sửa lỗi sai tên thuộc tính trong `closeEvent` (`self.quick_status` → `self.quick_status_panel`) để dừng hẳn `_tick_timer` khi thoát ứng dụng, kèm gọi `flush_diag_logger()` đẩy hết log còn đệm ra đĩa trước khi tắt.
  - `src/modules/auto_helper.py`: Bổ sung đầy đủ ~34 bảng `dict` và 3 `set` trạng thái theo `slot_key` còn thiếu trong `move_slot()` (Boss, Côn Bằng, Nhặt đồ, Bắt thú, Bia Truyền Thừa, Rương Uyên, Dash, Cổ Bí Tàn Văn...) để khi đổi vị trí cửa sổ không bị lệch/rò rỉ trạng thái sang nhân vật khác.
  - `src/modules/auto_helper.py`: Gỡ bỏ hoàn toàn mã tàn dư `_bia_paused_ac` và `_restore_bia_paused_auto_combat()` (nhất quán 100% nguyên tắc không bao giờ tắt Auto Đánh Quái của game).
- **P1 — Tối ưu hiệu năng, đĩa & tài nguyên:**
  - `src/diag_logger.py`: Nâng cấp ghi log theo cơ chế **đệm I/O (buffered)** gom mỗi `20` dòng hoặc `0.5s` mới mở/ghi đĩa 1 lần (vẫn ghi ngay tức thì cho `PY_ERROR`/`QT_CRIT`/`SYSTEM`, tự động flush qua `atexit`), giảm mạnh Disk I/O trên vòng lặp `70ms` / `33ms`.
  - `src/main.py`: Tạm dừng `quick_status_panel._tick_timer` (`500ms`) khi thanh Nhật ký đáy đang ẩn và bật lại ngay khi mở, tiết kiệm CPU chạy nền.
  - `src/modules/auto_helper.py`: Tắt dòng log spam `[LOOT] sched ALL` trong vòng lặp nhặt đồ; đưa `from boss_patterns import get_weapon_combat_band` lên đầu file thay vì import lặp lại trong vòng lặp nóng `70ms`.
  - `src/modules/ws_inspector.py` & `memory/captures/`: Dọn **148 file capture cũ (giải phóng 789.5 MB)**, giữ lại 20 file mới nhất; bổ sung cơ chế tự động giữ tối đa **30 file capture mới nhất** mỗi khi lưu gói tin mới.
- **P2 — Dọn dẹp code chết & cập nhật phiên bản:**
  - Xóa **9 hàm private chết** không còn caller (`5` trong `src/main.py`, `3` trong `src/packet_decoder.py`, `1` trong `src/modules/auto_helper.py`) và xóa `_valid_item_ids` / `_load_valid_item_ids()` không dùng.
  - Xóa toàn bộ **import thừa** ở 8 file (`diag_logger.py`, `boss_catalog.py`, `log_panel.py`, `quick_status_panel.py`, `fishing_helper.py`, `reforge_helper.py`, `ws_inspector.py`, `auto_helper.py`).
  - Cập nhật tiêu đề cửa sổ & log khởi động `TuTienManager` từ `"v5.0"` lên **`"v7.0"`**.

---

## [v7.00] — 2026-12-24
### Đại tu toàn bộ Giao diện (UI Overhaul) — Hệ thống Thiết kế tập trung, Activity Rail dọc & Zero-Horizontal-Scroll
- **Hệ thống Thiết kế tập trung (`src/ui_theme.py`):**
  - Hợp nhất toàn bộ bảng màu (Obsidian Dark Pro), typography, bo góc, card elevation, input focus ring và thanh cuộn siêu mảnh `6px` vào `build_app_stylesheet()`.
  - Thêm `enforce_no_horizontal_scroll()` áp quy chuẩn **Zero Horizontal Scroll** tự động cho mọi `QScrollArea`, `QListWidget` (bật `wordWrap` + `ElideRight`), `QTextEdit`, `QTableWidget`, và `QComboBox` (`AdjustToMinimumContentsLengthWithIcon`).
- **Sidebar v3 theo kiến trúc Activity Rail dọc (`src/sidebar_widget.py`):**
  - Đập bỏ thanh `QTabWidget` ngang bị tràn (`450px` trong khung `267px` có mũi tên cuộn ngang), thay bằng **Thanh Icon dọc `46px`** bên trái cùng + **Ngăn Module `QStackedWidget` rộng thoáng** bên phải — sẵn sàng mở rộng `10–20+` module tương lai mà không bao giờ tràn ngang.
  - Sửa tên hiển thị của `ReforgeHelperModule` (`"Module"` → **`"🔨 Tẩy"`**).
- **Khung cửa sổ chính & Thanh công cụ 2 tầng (`src/main.py`):**
  - Tách nhóm nút hiệu năng/hệ thống (`🍃 GPU`, `RAM`, `🔇`, `📐`, `CPU/RAM`) sang đuôi thanh Tab tài khoản (Hàng 2), giúp Hàng 1 rộng thoáng, ưu tiên hiển thị đồng hồ Boss và giảm chiều rộng tối thiểu cửa sổ từ **`1458px` → `< 1050px`** (vừa đẹp trên cả màn hình laptop `1366×768`).
- **Tối ưu bố cục nội bộ các Module (`src/modules/auto_helper.py`, `src/modules/ws_inspector.py`):**
  - Thiết kế lại thẻ nhân vật Auto (`SlotAutoCard`) gọn gàng, cân đối 5 dòng rõ ràng (Tổ đội / Nhặt & Theo / Boss + Dropdown / Sự kiện & Skill / Farm + Dropdown), rút gọn các nhãn checkbox dài (giữ đầy đủ giải thích trong Tooltip) — đạt **`0` thanh trượt ngang** trên toàn bộ 7 module, mọi sub-tab, Bảng Tổng và Nhật ký ở cả `1366×768` lẫn `1520×880`.

---

## [v6.72] — 2026-12-24
### Vá lỗi giải mã `RECV 0x59` đa vùng chiêu Boss, chặn Rương Uyên trong vùng Boss sống & CẤM vĩnh viễn tự tắt Auto Đánh Quái của game
- **Vá lỗi lệch 1 byte trong bộ giải mã `RECV 0x59` (`src/packet_decoder.py`):**
  - Bổ sung đọc byte cờ cuối (`_tail_f`) ở cuối mỗi bản ghi vùng trong `_parse_boss_zones_0x59()`: nâng tỷ lệ giải mã trên gói thật của **Hư Không Thôn Thiên Ma** từ `25` vùng (nhiều rác `4.65e-33`) lên **`141/141` vùng chuẩn xác 100% (`28/28` gói khớp byte cuối)** để 2 acc phụ nhìn thấy và né trọn vẹn các vùng nổ `4.7k–6.9k` dmg.
- **Chặn mở Rương Uyên khi đang đánh Boss sống (`src/modules/auto_helper.py`):**
  - Thêm điều kiện `and (not in_boss_zone)` vào nhánh `Ưu tiên 1a-ruong` để 2 acc phụ không bao giờ lao thẳng vào sát mặt **Bích Diễm Toan Nghê** để mở rương `#805` nằm ngay cạnh Boss.
- **KHÔNG BAO GIỜ tự tắt Auto Đánh Quái của game (`src/modules/auto_helper.py`):**
  - Gỡ bỏ hoàn toàn mọi lệnh gửi `15 81 02 01 00` và `tap_auto_combat_bg()` tắt Tự đánh ở toàn bộ hệ thống (Rương Uyên, trạng thái vận `0x5c`, Bia Truyền Thừa...). Tool tuyệt đối không bao giờ tự tắt Auto Đánh Quái của game nữa.

---

## [v6.71] — 2026-12-24
### Sửa triệt để lỗi spam `'Rương Uyên không còn ở đây.'` ở map ngoài Bích Diễm Uyên & gia cố Ground Click chống chạm UI/Minimap
- **Khóa cứng Rương Uyên chỉ chạy ở `map_id == 80` (Bích Diễm Uyên) (`src/modules/auto_helper.py`, `src/packet_decoder.py`):**
  - Sửa lỗi `handle_uyen_map_chests()` từng gắn mặt nạ `RECV 0xc4` vào `ch.map_id` hiện tại (vd Map 42 `Thần Hài Cốt Nguyên` khi rời Uyên), khiến tool spam dò `SEND 0x13 #801/#803/#807` trên Map 42 và bị báo `'Rương Uyên không còn ở đây.'`.
  - Bỏ nhánh đoán mò cả 8 rương `800..807` khi chưa có `0xc4` thật; bổ sung bắt chuỗi `'rương uyên không còn ở đây'` (`reason="gone"`) để tự bỏ qua rương đó `90s`.
- **Gia cố Ground Click chống chạm Mini Map (`src/ws_hook.py`, `src/game_slot_widget.py`):**
  - Bổ sung đầy đủ `pageX`, `pageY`, `screenX`, `screenY` trong `__dispatchSafeCanvasClick()`, chặn tuyệt đối khi `__tutienCanvasMode !== "normal"`, và thu hẹp thêm hộp click trung tâm về **`[0.38..0.62] × [0.34..0.64]`** (chỉ quanh nhân vật giữa màn hình).

---

## [v6.70] — 2026-12-24
### Bỏ tự gửi lệnh tắt/bật Tự đánh khi tiến lại & mở Rương Uyên
- **Giữ nguyên trạng thái Tự đánh ở Rương Uyên (`src/modules/auto_helper.py`):**
  - Gỡ bỏ lệnh tự nhấn `` ` `` tạm tắt/bật Tự đánh khi áp sát (`<= 1600px`), mở rương (`<= 65px`), và nhận `RECV 0x5c` của Rương Uyên (`eid 800..815`) để phù hợp khi bạn để mặc định chế độ **Đứng yên** treo map Uyên.
  - Giữ nguyên khóa đứng yên ưu tiên số 1 trong lúc vận (`0x5c`), tầm áp sát `<= 65px`, và cơ chế tự bỏ qua `45s` nếu báo quá xa 3 lần.

---

## [v6.69] — 2026-12-24
### Thêm chức năng sao chép lộ tuyến `📍 Chạy bãi` của 1 map từ nhân vật này sang nhân vật khác
- **Tab `⚙ Cài đặt` Auto (`src/modules/auto_helper.py`):**
  - Thêm dòng **`Chép sang:`** (chọn nhân vật đích hoặc **`👥 Tất cả nhân vật khác`**) + nút **`📋 Chép tuyến`** ngay trong mục **`📍 Cài đặt Chạy bãi`**.
  - Sao chép trọn bộ tọa độ điểm, tên map, ngưỡng rời bãi và chế độ đảo chiều của map đang chọn sang nhân vật đích, lưu bền vào `memory/farm_routes.json` và tự reset `_route_state` của nhân vật đích để áp dụng ngay lập tức.

---

## [v6.68] — 2026-12-24
### Khóa `Chạy bãi` chỉ chạy đúng map có sơ đồ & Đặt ưu tiên số 1 tuyệt đối cho mọi trạng thái "vận" (`0x5c`)
- **Chạy bãi chỉ hoạt động ở map đã vẽ sơ đồ (`src/modules/auto_helper.py`):**
  - Khi chọn chế độ **`Chạy bãi`**, nếu chuyển sang map chưa có sơ đồ (`< 2` điểm) sẽ **nhả phím và đứng yên chờ**, tuyệt đối không rơi xuống chạy `Farm quái` tự do (vẫn giữ nút bật để khi quay lại đúng map có sơ đồ sẽ tự động chạy tiếp). Chỉ chế độ **`Farm quái`** mới tự chạy ở mọi map.
- **Ưu tiên số 1 tuyệt đối cho mọi trạng thái "vận" (`src/modules/auto_helper.py`):**
  - Đưa khóa đứng yên khi đang vận (`_follower_channeling_until` từ `RECV 0x5c state=0` và `_bia_lock_until` khi giải Bia Truyền Thừa) lên **đầu vòng điều khiển** (ưu tiên cao hơn cả Boss, Sự kiện, Nhặt đồ, Farm quái, Chạy bãi).
  - Mở rộng cơ chế tạm tắt thật **Tự đánh (`Săn quái`)** bằng phím `` ` `` cho **tất cả** vật thể có trạng thái vận (mở rương, thu hoạch linh thảo, đào Khư Bảo `node=513`, đọc Bia...) và tự bật lại sau `180ms` khi vận xong, triệt tiêu lỗi `26` lần di chuyển làm hủy vận trong file test CS11.

---

## [v6.67] — 2026-12-24
### Sửa lỗi `AttributeError: 'CharacterState' object has no attribute 'x'` & lập ghi chú phòng ngừa tái phát (`docs/DEV_NOTES.md`)
- **Sửa triệt để toàn bộ 3 vị trí fallback nhầm sang `ch.x` / `ch.y` (`src/modules/auto_helper.py`):**
  - `_tick_boss_and_loot_movement` (Thần Thức Tảo dãn cách), `handle_than_thuc_feedback`, và `_on_route_add_point` (Lưu vị trí Chạy bãi) nay chỉ lấy tọa độ từ `self._slot_pos.get(slot_key)` (nếu `None` trả `0.0` / bỏ qua).
- **Phòng ngừa tái phát (`docs/DEV_NOTES.md`):**
  - Ghi rõ danh sách thuộc tính hợp lệ của `CharacterState` (không có `.x`, `.y`, `.hp_max`, `.mp_max`) và bổ sung bước kiểm tra AST tự động cho mọi bản sửa sau này.

---

## [v6.66] — 2026-12-24
### Chuyển sang chọn thủ công kiểu Đánh Boss (`Cận chiến` / `Đánh xa`) bằng Dropdown cho từng nhân vật
- **Bỏ hoàn toàn tự nhận diện tầm đánh theo vũ khí (`src/boss_patterns.py`, `src/modules/auto_helper.py`):**
  - Thêm dropdown **`Cận chiến`** / **`Đánh xa`** (`boss_style`) ngay cạnh checkbox **`⚔ Đánh Boss`** trên từng thẻ nhân vật trong Tab `🎮 Cửa sổ` (lưu riêng từng acc trong `auto_helper.json`, giữ nguyên khi kéo thả đổi vị trí tab).
  - Thêm `forced_mode` vào `get_weapon_combat_band()` và hàm trung tâm `_get_slot_combat_band()` áp dụng đồng nhất cho toàn bộ logic đánh Boss: né đa chiêu `1B`, chặn Dash lao bụng Boss, bảo vệ nhặt đồ quanh Boss sống, tách bom Côn Bằng, lùi sau hồi sinh, và giữ cự ly / xoay vòng quanh Boss (Cận chiến: `56–116px`; Đánh xa: `420px + body_r`).
  - Vô hiệu hóa `handle_weapon_detected()` để skill phụ tu hay đòn đánh không bao giờ tự ghi đè kiểu đánh Boss bạn đã chọn.

---

## [v6.65] — 2026-12-23
### Nâng cấp `👁 Thần Thức Tảo` dãn cách theo vùng đã quét (`420px`, chia sẻ cùng map/kênh)
- **Chống quét trùng 1 chỗ vô ích (`src/modules/auto_helper.py`):**
  - Ghi nhớ các vòng tròn đã quét thành công (`RECV 0x62`, kể cả khi người chơi tự bấm tay) theo `(map_id, channel)` với **bán kính dãn cách `420px`** (`~1,45×` tầm quét `290px`) và thời hạn **`210s` (3,5 phút)**.
  - Chia sẻ vùng đã quét giữa mọi acc cùng map/kênh (kèm giữ chỗ tạm `12s` khi vừa gửi lệnh để 2 acc đứng gần nhau không bắn trùng cùng giây).
  - Giữ nguyên CD Thần Thức sẵn sàng khi đứng yên 1 bãi / chờ Boss; vừa di chuyển sang khu vực mới (`> 420px` khỏi tâm cũ) lập tức quét ngay, và tự xóa sạch vùng đã quét khi phát hiện **Bia Truyền Thừa mới (`eid` mới chưa lộ)** xuất hiện trên kênh.

---

## [v6.64] — 2026-12-23
### Gỡ bỏ hoàn toàn tự gỡ kẹt Auto-Combat (Ưu tiên 5) & Hiển thị trực tiếp lượt Bia Truyền Thừa trong ngày + số Bia trên map
- **Gỡ bỏ hoàn toàn `Ưu tiên 5` (`src/modules/auto_helper.py`):**
  - Xóa hoàn toàn logic tự phát hiện & lùi góc tường khi treo Auto-Combat của game (và xóa điều kiện `want_ac_unstuck`), trả lại 100% quyền kiểm soát khi không bật `🌀 Farm` hay `🏃 Theo ĐT`.
- **Hiển thị trực tiếp `🗿 Bia: X · Map: Y` trên thẻ nhân vật (`src/modules/auto_helper.py`):**
  - Thêm nhãn `lbl_bia` ngay góc phải dòng tên nhân vật trong Tab `🎮 Cửa sổ`, tự cập nhật realtime theo **`c[2]` chuẩn từ server** (`daily_event_counters` — đồng bộ cả vào `memory/bia_history.json` và dòng log hoạt động) và **số Bia đang có trên map/kênh hiện tại** (`RECV 0x7b etype=14`).

---

## [v6.63] — 2026-12-23
### Sửa triệt để lỗi chế độ Tự đánh (`Săn quái`) ngắt mở Rương Uyên & vòng lặp `'Lại gần Rương Uyên hơn để mở.'`
- **Tắt/bật thật sự Tự đánh (`Săn quái`) ngay trong Unity client (`src/ws_hook.py`, `src/game_slot_widget.py`, `src/modules/auto_helper.py`):**
  - Phát hiện từ gói tin CS11 (`ws_CS11_G1S2_20261223_215316_p01.json`): gửi thô `SEND 15 81 02 01 00` qua WebSocket **không** làm Unity client dừng AI `Săn quái` cục bộ (CS11 vẫn đánh `104` đòn và di chuyển `1.193` gói `0x09` trong khi `ac=False`, liên tục làm ngắt mở rương!).
  - Thêm `window.__tutienTapAutoCombat()` & `GameSlotWidget.tap_auto_combat_bg()` gửi phím tắt nền `` ` `` (`Backquote`) trực tiếp vào `#unity-canvas` để Unity **tạm tắt hẳn `Săn quái` trước khi mở rương (chờ `0.35s` đứng yên hẳn rồi mới gửi `0x13`)**, và tự bấm `` ` `` bật lại ngay khi mở xong rương.
- **Triệt tiêu vòng lặp `126` lần `'Lại gần Rương Uyên hơn để mở.'` (`src/packet_decoder.py`, `src/modules/auto_helper.py`):**
  - Thu hẹp tầm áp sát rương từ `<= 165px` → **`<= 65px`** để nhân vật tiến sát hẳn vào tâm rương đã lưu trước khi dừng mở.
  - Bắt thông báo `'Lại gần Rương Uyên hơn để mở.'` (`reason="too_far"`) trong `packet_decoder.py`: nếu đã sát rương mà vẫn báo quá xa **3 lần liên tiếp** → tự bỏ qua rương đó `45s` và bật lại Tự đánh ngay, không bao giờ kẹt lặp lại.

---

## [v6.62] — 2026-12-23
### Thêm chế độ `📍 Chạy bãi` (A → B → C → D → A) riêng từng nhân vật & từng map + Dropdown chọn chế độ Farm
- **Dropdown chọn chế độ ngay cạnh checkbox `🌀 Farm` (`src/modules/auto_helper.py`):**
  - Thêm hộp chọn **`Farm quái`** (mặc định — chạy tự do săn pack như cũ) và **`Chạy bãi`** (xoay vòng các điểm A → B → C → D → A đã lưu theo map) riêng cho từng cửa sổ nhân vật.
- **Cài đặt Chạy bãi trong Tab `⚙ Cài đặt` Auto (`memory/farm_routes.json`):**
  - Thiết lập riêng theo **từng nhân vật** và **từng map**: chọn nhân vật, đứng tại vị trí bãi bấm **`📍 Lưu vị trí`** → tự động lấy tên map ở điểm đầu tiên và lưu sơ đồ điểm cho map đó; hỗ trợ **`🗑 Xóa điểm`**, **`🧹 Xóa map`**, chọn ngưỡng rời bãi (`<= 0 / 1 / 2` quái lẻ), và chế độ vòng tròn (`A→B→C→D→A`) hoặc đảo chiều (`A↔D`).
- **Luồng vận hành `Priority 4A: Chạy bãi` (`src/modules/auto_helper.py`):**
  - Di chuyển giữa các điểm bằng **Ground Click (Unity A\*)** nối nhịp `0.42–0.52s` (tự cộng lệch tâm ngẫu nhiên `±35–62px` chống lặp quỹ đạo bot, tự dự phòng NavGrid A\* + WASD ở Mini/ẩn nền hoặc khi bị kẹt).
  - Vào tới bãi (`<= 190px`) lập tức dừng di chuyển nhường **Tự đánh (H)** clear; khi quái quanh bãi tụt xuống `<= ngưỡng cài đặt` (hoặc tối đa `18s`) tự nối nhịp chuyển sang điểm kế tiếp. Nếu map hiện tại chưa có tuyến (`< 2` điểm) tự dự phòng về `Farm quái` tự do.

---

## [v6.61] — 2026-12-23
### Siết chặt vùng Ground Click chống chạm UI/Bản đồ + Chỉ click khi chuyển bãi (giảm bật/tắt Tự đánh & giật 180°)
- **Chống tuyệt đối click nhầm nút UI / kính lúp Bản đồ (`src/game_slot_widget.py`, `src/ws_hook.py`):**
  - Thu gọn vùng Ground Click về **hộp mặt đất tinh khiết giữa màn hình `[0.34..0.66] × [0.30..0.68]`** (kèm đệm pixel tối thiểu `>= 300px` ngang và `>= 175px` dọc trên cửa sổ hẹp, và hàng rào cứng lớp 2 ngay trong JS `__tutienClickGroundFrac`), cách xa hoàn toàn Avatar, Tổ đội, khung Chat, Minimap + nút kính lúp Bản đồ, Menu trên, Thanh kỹ năng dưới và cột icon phải.
  - Chỉ cho phép Ground Click ở cửa sổ chính (`>= 720×420`); tự động tắt Ground Click ở cửa sổ **Mini / ẩn nền** để tránh đè nút HUD trên khung nhỏ (tự dự phòng sang NavGrid A\* + WASD).
- **Tối ưu chuyển bãi & chống đứng im khi bị popup che (`src/modules/auto_helper.py`):**
  - Khi đang đứng trong bãi đông (`>= 3` quái trong `360px`) và đang ra đòn bình thường: **ngừng Ground Click**, nhường trọn cho **Tự đánh (H)** xả combo clear bãi (loại bỏ `52%` click thừa, giảm bật/tắt Tự đánh từ `39 lần/phút` xuống mức tự nhiên khi rời bãi).
  - Khi chạy xa chuyển bãi (`> 280px`): nối nhịp click **`0.42–0.52s`** để chạy thẳng 1 mạch tới bãi mới trước khi Unity dừng bật AC kéo ngược 180°, vừa vào rìa bãi mới (`<= 210px`) thì dừng click ngay để Tự đánh tự bật lại.
  - Thêm tự dự phòng chống kẹt popup (`_farm_gc_fallback_until`): nếu Ground Click bị đứng im (`>= 1.35s`, vd: có popup che màn hình) sẽ tự chuyển sang NavGrid + WASD trong `2.5s` để nhân vật không bao giờ ngưng di chuyển.

---

## [v6.60] — 2026-12-23
### Nâng cấp di chuyển `🌀 Farm quái` bằng Click Chuột Nền Ngoài Mặt Đất (Ground Click + Unity A\*)
- **Click chuột nền an toàn HUD (`src/ws_hook.py`, `src/game_slot_widget.py`):**
  - Thêm `window.__tutienClickGroundFrac(xf, yf)` & `__dispatchSafeCanvasClick()` (gửi đầy đủ `pointermove`/`mousemove` trước `pointerdown`/`mousedown` + `pointerup`/`mouseup`/`click` sau `45ms`), hoàn toàn là sự kiện tổng hợp (`ev.isTrusted === false`) nên **không cướp chuột Windows**, **không kích hoạt Manual Override**, và tự động nhường khi người chơi đang giữ chuột (`__pointerHeld`) hoặc đang gõ khung Chat (`INPUT`/`TEXTAREA`).
  - Thêm `GameSlotWidget.compute_safe_ground_click_frac()` + `can_ground_click_bg()` + `click_ground_offset_bg()`: quy đổi vector lệch thế giới `(dx, dy)` sang tọa độ mặt đất sạch HUD bằng kẹp tia từ tâm `(0.50, 0.50)`, né 100% khung **Avatar/Tổ đội**, **khung Chat**, **Minimap tròn**, **thanh Menu trên**, **thanh Kỹ năng dưới**, và **cột icon phải** ở mọi độ phân giải (kể cả chế độ Mini).
- **Tích hợp Ground Click vào `Priority 4: 🌀 Farm quái` (`src/modules/auto_helper.py`):**
  - Thay thế giữ phím WASD khi chạy giữa các bãi quái bằng nhịp **Ground Click mỗi `0.72–0.96s`** (hoặc click ngay sau `0.28s` nếu vừa đổi mục tiêu / mục tiêu dịch chuyển `> 160px`), nhả sạch WASD để **Unity WebGL tự tìm đường A\*/NavMesh vòng mượt qua mọi vách tường, cột đá và chướng ngại vật** mà không cần bật bản đồ lớn.
  - Giữ nguyên logic **Smart Pack-Skipping** (`<= 2` quái lẻ → sang pack `>= 4` quái), né Cổng chuyển map (`_steer_avoid_portals`), và chỉ Dash khi có đường thẳng thông thoáng (`has_line_of_sight` + `is_dash_path_clear`) đồng thời tự nối nhịp click ngay sau khi Dash xong (`~0.25s`).
  - Tự động dự phòng mượt sang **NavGrid A\* + WASD** nếu cửa sổ game đang thu nhỏ/ẩn nền (`1×1`). Giữ nguyên WASD + Dash cho giao chiến Boss & né AoE (`Priority 1`).

---

## [v6.59] — 2026-12-23
### Gỡ bỏ `🐾 Farm pack` riêng & Hợp nhất thành `🌀 Farm quái` tối ưu EXP/phút + chống vướng tường tự nhiên
- **Gỡ bỏ checkbox `🐾 Farm pack` (`src/modules/auto_helper.py`):**
  - Hợp nhất toàn bộ logic săn pack vào duy nhất **`🌀 Farm quái`** (tự tương thích ngược: cấu hình cũ đang bật `farm_pack` sẽ tự chuyển sang `farm_mob`).
- **Tối ưu EXP/phút (chủ động bỏ quái lẻ chuyển sang pack lớn):**
  - Khi quanh nhân vật (`<= 360px`) chỉ còn **`<= 2` con quái lẻ**, tự động quét pack lớn (`>= 4` quái trong bán kính `280px`, tầm `360..1550px`, ưu tiên mạnh `-260px` cho pack có đường thẳng thông thoáng, bỏ qua pack sau tường xa `> 1050px`) để bỏ ngay quái lẻ chạy sang pack mới thay vì kẹt chờ bãi hồi sinh.
- **Tối đa hóa di chuyển tự nhiên, chống kẹt/cạ tường (`src/nav_grid.py`, `src/modules/auto_helper.py`):**
  - Cho phép `NavGrid` học cả tường nằm sát mép ô `64×64px` khi bị kẹp `>= 3` lần (gỡ khỏi `walkable`), tăng `max_nodes = 850` cho A\*, nâng phạt cạ sát tường lên `+1,25` để đường chạy luôn cách tường thoáng 1 ô, mở rộng đệm kiểm tra Dash lên `220px`, và lập tức loại bỏ quái bị vướng trong `25s` thay vì rung lắc tại chỗ.

---

## [v6.58] — 2026-12-23
### Hệ thống Bản đồ Lưới Tự Học (`NavGrid 64×64px`) + Tìm đường A\* vòng vật cản cho Farm Quái / Farm Pack
- **Tạo module `src/nav_grid.py` (`NavGridManager`, lưu bền `memory/nav_grid.json`):**
  - Tự động học ô thông thoáng (`walkable`) từ tọa độ nhân vật & vị trí quái sống (`RECV 0x46`), và tự học ô chướng ngại vật/tường (`blocked`) mỗi khi nhân vật bị kẹp trục X/Y trong lúc di chuyển.
  - Hỗ trợ chiếu tia đường thẳng (`has_line_of_sight`), kiểm tra tia Dash an toàn (`is_dash_path_clear`), và tìm đường **A\* 8 hướng siêu nhẹ (`< 0,5ms`)** có kéo thẳng dây (*string-pulling*) + phạt nhẹ cạ sát tường để giữ khoảng cách thoáng 1 ô quanh đá/vách tường và vùng cấm Cổng (`320px`).
- **Tích hợp vào `Farm Quái` & `Farm Pack` (`src/modules/auto_helper.py`):**
  - Ưu tiên mạnh mục tiêu quái/pack có đường thẳng thông thoáng (`-180px` / `-220px` điểm ưu tiên) thay vì đâm thẳng sang quái sau vách tường.
  - Khi mục tiêu nằm sau vật cản: tự bám theo waypoint vòng góc từ A\*; nếu bị tường kín chặn hoàn toàn → bỏ qua `20s` để chuyển ngay sang cụm quái đánh được, tối ưu uptime đánh quái.
  - Chặn Dash đâm vào tường/đá bằng `is_dash_path_clear()`.

---

## [v6.57] — 2026-12-23
### Lọc phẩm chất Linh Thú khi tự bắt (`Phàm / Linh / Huyền / Địa / Thiên / Thần`) & tự dừng khi đủ 3 lượt/ngày
- **Giải mã phẩm chất thú từ `RECV 0xB5` & mở rộng `0x49` (`src/packet_decoder.py`):**
  - Giải mã đầy đủ `species_byte` và `tier_byte` (`0=Phàm, 1=Linh, 2=Huyền, 3=Địa, 4=Thiên, 5=Thần`) trong `RECV 0xB5`, đồng thời bắt tên + tọa độ từ `RECV 0x49` cho cả các thú có `eid < 900000` (`kind 140..199`).
  - Bắt thêm thông báo giới hạn `3 linh thú/ngày` (`"khế ước đủ 3 linh thú"`) thành `kind="daily_limit"`.
- **Bộ chọn phẩm chất tối thiểu & tự dừng khi hết lượt (`src/modules/auto_helper.py`):**
  - Thêm mục chọn **`🐾 Bắt Linh Thú từ phẩm chất`** trong tab `⚙ Cài đặt` của module Auto (`Tất cả (Phàm+) / Linh+ / Huyền+ / Địa+ / Thiên+ / Thần`, lưu bền vào `accounts.json`).
  - Tự bỏ qua thú dưới ngưỡng phẩm chất đã chọn (không đuổi theo, không tốn Phù Khế Ước & 3 lượt bắt/ngày); hiển thị rõ phẩm chất `[Thiên] Thao Thiết Ấu` trong log khi bắt, và tự tạm dừng khi acc đã khế ước đủ 3 linh thú trong ngày.

---

## [v6.56] — 2026-12-23
### Thêm cơ chế tự phát hiện & thoát kẹt góc tường khi treo Auto-Combat / Farm
- **Ưu tiên 5 — Tự cứu kẹt góc (`src/modules/auto_helper.py` → `_tick_boss_and_loot_movement`):**
  - Khi nhân vật đang bật Auto-Combat (`ch.auto_combat == True`) ngoài bãi quái (có quái sống trong `nearby_mobs`, không đang đánh Boss / Sự kiện / Theo Đội trưởng / Câu cá / thao tác tay), nếu bị kẹp trong bán kính `<= 38px` suốt `>= 5,5 giây` mà **không ra được đòn đánh nào** (`>= 4,0s` không có `SEND 0x0a`):
  - Tool tự tạm ngắt Auto-Combat (`15 81 02 01 00`), tính góc lùi & vòng **`±115°`** tránh hướng bầy quái bên kia vách tường (đảo chiều mỗi lần nếu kẹt góc chữ L, có né cổng dịch chuyển & hỗ trợ Dash nếu an toàn) trong `1,45 giây`, rồi tự bật lại Auto-Combat (`15 81 02 01 02`) và ghi log `🧱 Phát hiện kẹt góc tường...`.

---

## [v6.55] — 2026-12-23
### Gỡ bỏ hoàn toàn tính năng tự dịch chuyển kênh khi Boss xuất hiện
- **Gỡ bỏ `_try_auto_switch_boss_channel` và toàn bộ biến trạng thái liên quan (`_prev_live_boss_keys`, `_live_boss_init_done`, `_boss_auto_ch_ts`) trong `src/modules/auto_helper.py`:** `handle_live_bosses` trở về chỉ cập nhật danh sách `self._live_bosses` gọn nhẹ, không tự động gửi gói đổi kênh khi Boss ra; giữ nguyên tính năng đổi kênh theo Đội trưởng và `🔄 Về Boss` khi hồi sinh.

---

## [v6.54] — 2026-12-23
### Khắc phục triệt để tự chuyển khu khi đứng đợi Boss & xả Dash dây cung cho Thiên Lý Hành Vân
- **Tự chuyển khu Boss ổn định 100% (`src/modules/auto_helper.py` → `_try_auto_switch_boss_channel`):**
  - Ngoài kích hoạt tức thì khi có `new_keys` từ `RECV 0x58`, bổ sung quét lại mỗi `2,5s` cho các acc đang đứng chờ sẵn trên map (không còn bị lỡ nếu vừa tele vào map sau khi Boss ra 1 giây, hoặc `ch.channel == 0` chưa rõ khu khi đứng đợi từ trước); tự chặn nhảy ngang khi đang nhặt đồ Boss vừa chết (`_boss_loot_hold_until`) hoặc đang đánh Boss ở khu hiện tại.
- **Sửa 2 lỗi làm hụt tần suất xả Dash trên Cận chiến & Đánh xa (`src/modules/auto_helper.py`):**
  - **Hình học dây cung (Chord Dash):** Thay vì lướt tiếp tuyến thuần làm văng quá `dash_max_r` (`sqrt(130² + 192²) = 232px`), tính hướng dây cung `cos(a)·tangent + sin(a)·inward` để cú Dash `192px` đáp chính xác sang phía bên kia vòng đánh Boss mà không văng khỏi tầm đánh.
  - **Không tự phạt tụt stack oan:** Gỡ phạt xóa stack xuống `0,5` trong `_get_dash_charges` khi 1 cú bấm Shift bị kẹt animation tung chiêu (chỉ hạ nhẹ xuống `1,15`, yêu cầu 2 lần trượt liên tiếp mới hạ `max_stacks`, tốc độ hồi chuẩn `3,0s/stack`, ngưỡng xả `>= 1,90` để luôn chừa đủ `>= 1` stack né Tuyệt Sát).

---

## [v6.53] — 2026-12-22
### Sửa triệt để lỗi nhân vật đứng yên giật tới lui khi tự bám mây Nguyên Khí Triều
- **Chốt trễ hai ngưỡng chuẩn (Hysteresis `_nk_chasing_slots`) cho Nguyên Khí Triều (`src/modules/auto_helper.py`):**
  - Gỡ bỏ vùng chết `140..220px` (trước đây khi chạm `218px` không thả phím mà rơi xuống nhánh khác kéo ngược ra `222px` gây giật qua lại liên tục). Giờ hễ `dist_nk > 210px` sẽ bám mây liên tục tới tận **`<= 125px`** rồi mới thả phím đứng gọn trong mây (`continue`).
  - Chỉ kiểm tra kẹt tường/đá (`0,95s`) khi không đang giữa nhịp lách vòng `1,25s`, tránh đảo hướng `±75°` liên tục.
- **Chống kẹt đối đầu 180° ở vùng né Cổng Dịch Chuyển (`src/modules/auto_helper.py` → `_steer_avoid_portals`):**
  - Khi vòng mây (hoặc mục tiêu) nằm thẳng phía sau Cổng Dịch Chuyển (`inward > 0.50`), bổ sung thành phần tiếp tuyến `(-ny, nx)` để nhân vật **lượn vòng mượt qua cổng** thay vì bị đẩy bật ngược 180° gây đứng giật tại mép `340..420px`.

---

## [v6.52] — 2026-12-22
### Sửa 2 lỗi chí mạng làm `🐋 Tự Kéo Cá Kình` không tự bấm Space & bị tắt khi chuyển tab
- **Sửa lỗi `NameError: name 'sess' is not defined` trong `_tick_ca_kinh` (`src/modules/fishing_helper.py`):**
  - Gỡ bỏ 3 dòng lọc `sess["prev_g_mid"]` bị chèn nhầm từ nhánh câu cá thường vào giữa `_tick_ca_kinh` (vốn dùng biến `st` và vùng xanh di chuyển liên tục), vốn làm crash mỗi khung hình ngay sau `CA_KINH_BEGIN` trước khi kịp gọi `set_space_key_bg()`.
- **Sửa lỗi `CA_KINH_END Bỏ chọn` khi thu gọn Sidebar hoặc chuyển sang tab khác (`src/modules/fishing_helper.py` → `_selected_slot_keys`):**
  - Đổi `cb.isVisible()` thành `not cb.isHidden()` để danh sách các acc đã tick không bao giờ bị trả về rỗng khi người dùng ẩn Sidebar hoặc mở tab module khác (WS Inspector, Auto, Chợ...).
- **Kiểm định trực tiếp trên clip Kéo Cá Kình thực tế:** Chạy `_tick_ca_kinh()` với Sidebar đang ẩn và nạp khung hình thật từ video Tuyết Kình — xác nhận 0 lỗi, giữ chọn đủ 3 acc và bấm/nhả `Space` chính xác theo vùng xanh di chuyển.

---

## [v6.51] — 2026-12-22
### Hoàn thiện toàn diện chức năng Bia Truyền Thừa (Quét → Chạy tới & Tương tác → Giải chuẩn luật 6s → Đối chiếu thưởng → Ghi nhớ lượt theo ngày)
- **Giải mã riêng kết quả Ngộ Đạo & bộ đếm lượt ngày (`src/packet_decoder.py`, `src/main.py`):**
  - Tách riêng `"bia_result_msgs"` từ `RECV 0x51` (`Ngộ đạo thành! Truyền thừa: ...` / thất bại / hết lượt), không đổ nhầm vào `boss_reward_msgs`.
  - Giải mã chuỗi bộ đếm sự kiện trong ngày `d=<day>;c=<nums>` vào `"daily_event_counters"`.
- **Quét Thần Thức Tảo thông minh (`src/modules/auto_helper.py`):**
  - Cấm bấm `15 bd 05 00` khi đang mở bảng Ngộ Đạo (`s=1`) hoặc khi mọi Bia trên map đã lộ (`v=1`) / giải xong (`s=4` / `n >= 5`); tăng đệm hồi CD (`+1,5s` / `31,8s`) để không bao giờ bấm hụt `"hồi còn 5 giây"`.
- **Chia sẻ tọa độ toàn map & Tương tác trực tiếp (`src/modules/auto_helper.py`):**
  - Mở rộng tầm chạy tới Bia đã lộ (chia sẻ từ acc khác cùng map/khu) từ `580px` lên **`2.200px`**.
  - Tạm tắt Auto-Combat (`15 81 02 01 00`) 1 lần duy nhất khi tới sát Bia & trong suốt phiên Ngộ Đạo (khôi phục `02` sau khi hoàn thành), tránh bật/tắt 6 lần liên tiếp.
  - Gửi trực tiếp gói tương tác chuẩn **`SEND 0x13 f8 07`** (ID Bia `508`, fallback `Enter` ở lượt 3).
- **Tốc độ giải tự nhiên đúng luật 6 giây & Đối chiếu thưởng thật (`src/modules/auto_helper.py`):**
  - Chờ hết `6,2–6,7s` hiển thị ký tự cổ + `0,36–0,54s/ký tự` (`~8,1–9,0s` cho đề 5 ký tự, `~8,9–10,1s` cho đề 7 ký tự).
  - Tích hợp `FeatureVerifier("TRUYEN_THUA_BIA")`: chỉ đánh dấu `PASS` và ghi nhận thưởng khi server xác nhận `"Ngộ đạo thành!"` hoặc `s=4`.
- **Ghi nhớ lượt & Bia đã giải bền vững theo ngày (`memory/bia_history.json`):**
  - Lưu khóa `(map_id, channel, eid)` theo ngày `YYYY-MM-DD` (tự nhận diện Bia mới spawn trùng `eid` nếu `rem_sec` tăng > 300s), thống kê rõ số lượt Ngộ Đạo thành công & tổng `Truyền Thừa Ngọc Giản` trong ngày của từng acc.

---

## [v6.50] — 2026-12-22
### Sửa lỗi tử vong phút chót trên Boss Nguyên Anh (`Quy Khư Hải Hoàng`), bảo vệ Đánh Xa sau hồi sinh & chống trùng khóa Boss `0x58`
- **Tối ưu nhánh áp sát nhặt đồ khi Boss sắp chết (`src/modules/auto_helper.py` — nhánh 2c):**
  - Với Boss máu lớn (`68M+` như `Quy Khư Hải Hoàng`), chỉ áp sát khi Boss còn **`< 3%`** (hoặc `< 5%` và `<= 1,8M HP` với Boss nhỏ/vừa) thay vì lao vào sớm từ `5%` (`3,4M HP`).
  - Giữ vòng chờ nhặt đồ an toàn **`75..120px`** (đủ tầm nhặt đồ tức thì) thay vì đứng im tại `10px` giữa tâm Boss; nếu lỡ bị đẩy vào `< 75px` thì lùi nhẹ ra ngoài, và chỉ dùng Dash áp sát khi khoảng cách `>= 340px` (tránh Dash lố `240px` đâm thẳng vào người Boss).
- **Bảo vệ Đánh Xa sau khi tự hồi sinh cạnh Boss (`src/modules/auto_helper.py` — `handle_self_death` & nhánh 2b-bis):**
  - Ghi nhận mốc hồi sinh `_just_revived_ts` và đặt lại `repost_mode = "back"` khi đang đánh Boss → trong `2,5s` đầu sau hồi sinh, nhân vật đánh xa (Cung/Trượng/Quạt...) lập tức lùi ra khỏi tầm cận chiến/Donut (`>= 270px`) thay vì đứng tại điểm hồi sinh ăn chu kỳ chiêu 7s kế tiếp; đồng thời sửa nhãn log hồi sinh đúng chế độ (`⚔ Đánh Boss` vs `🌀 Farm quái`).
- **Chống trùng khóa khi có 2 Boss cùng Map/Khu trong `RECV 0x58` (`src/packet_decoder.py` → `_parse_world_bosses_0x58`):**
  - Nếu cùng 1 gói `0x58` trả về 2 cá thể Boss trùng `boss_id:map_id:channel` (vd 2 `Bích Diễm Toan Nghê` ở Bích Diễm Uyên Khu 1 khác `expire_ts`), tự tách khóa thành `boss_id:map_id:channel:expire_ts` để không ghi đè lẫn nhau.
- **Sửa lỗi nhỏ hiển thị & lặp sự kiện (`src/modules/auto_helper.py`):**
  - Thêm cooldown `3,0s` sau khi nộp đáp án **Ngộ Đạo Bia** để không đọc lại đề sau `0,18s`.
  - Cắt bỏ tiền tố ký tự thừa (`Q \`) trước chuỗi `"Khế ước thành công"` trong log bắt Linh Thú.

---

## [v6.49] — 2026-12-22
### Phân biệt rõ giá Linh Thạch (`flag == 0`) vs Tiên Thạch (`flag != 0`) trên Sạp cá nhân & Chặn cảnh báo/tự mua nhầm
- **Giải mã đơn vị tiền tệ Sạp (`src/packet_decoder.py` → `_parse_stall_listings_0x81`):**
  - Bổ sung trường `"currency"` (`"LT"` khi `flag == 0`, `"TT"` khi `flag > 0`, `"UNKNOWN"` khi thiếu) song song với `"flag"` trong gói `RECV 0x81 01`.
- **Tách riêng Linh Thạch & Tiên Thạch trong Canh Chợ / Tự Mua (`src/modules/market_scanner.py` → `update_stall_listings`):**
  - Khắc phục lỗi hiển thị nhầm `"1.500 LT"` khi có món treo bằng **Tiên Thạch** (`flag != 0`, vd: `Song Sinh Hồi Âm #65476` giá `1.500 Tiên Thạch` lúc `19:53:09`).
  - Món treo bằng **Tiên Thạch (`flag != 0`)** tuyệt đối không so sánh với giá trần Linh Thạch (`max_price`), không bắn thông báo mua nhầm LT, không bao giờ gửi lệnh tự mua; chỉ ghi log rõ `💎 [Sạp · Tiên Thạch] ... — bỏ qua tự mua`.
  - Nhóm `🔴 Toàn bộ Linh Văn Đỏ` cũng phân tách rõ: chỉ bắn thông báo mua cho món treo bằng **Linh Thạch (`flag == 0`)**, còn Linh Văn Đỏ treo bằng **Tiên Thạch** chỉ ghi log `💎 [Linh Văn Đỏ · Tiên Thạch] ... — bỏ qua tự mua`.

---

## [v6.48] — 2026-12-22
### Tự nhảy khu siêu tốc khi Boss xuất hiện & Tối ưu xả Dash cho Linh Văn Thiên Lý Hành Vân (giữ 1 stack dự phòng)
- **Tự nhảy khu siêu tốc khi Boss vừa ra (`src/modules/auto_helper.py` → `handle_live_bosses`):**
  - Ngay khi gói `RECV 0x58` phát hiện Boss mới xuất hiện ở đúng `map_id` acc đang đứng chờ (và đang bật `⚔ Đánh Boss`), nếu acc đang ở khu không có Boss → tự gửi ngay gói đổi khu WebSocket **`SEND 15 c0 02 02 02 <zz(khu-1)>`** (`< 50ms`).
  - Ưu tiên chọn khu hòa bình (`< 50`, tránh khu PK `51` trừ khi chỉ có khu PK), đồng bộ cả đội về cùng khu Đội trưởng nếu Đội trưởng đã ở khu có Boss; không nhảy ngang nếu đang đánh Boss khác hoặc đang câu cá.
- **Tối ưu xả Dash cho Linh Văn Thiên Lý Hành Vân — luôn giữ lại 1 stack né Tuyệt Sát (`src/packet_decoder.py`, `src/main.py`, `src/modules/auto_helper.py`):**
  - Bắt gói lướt thật `SEND 0x28` (`dash_sent`) để theo dõi số stack Dash realtime của từng acc (tự hiệu chỉnh `2..3` stack tối đa, hồi `~3,5s/stack`).
  - **Quy tắc xả Dash:** Né Tuyệt Sát / AoE nguy hiểm (`1A/1B`) vẫn được dùng hết stack để giữ mạng; trong giao chiến thường, hễ **`dash_charges >= 2,0`** (luôn chừa sẵn **`>= 1` stack dự phòng**) và điểm đáp an toàn (`_is_boss_dash_safe`):
    - **Cận chiến (Case 1):** lập tức Dash vòng quanh Boss (`CD 0,55s`), không bị chặn bởi vòng nhỏ vô hại.
    - **Đánh xa (Case 2):** tự Dash tiếp tuyến trái/phải vuông góc với Boss (`CD 0,65s`), giữ nguyên khoảng cách xa an toàn `[w_min_r..w_max_r]` nhưng vẫn kích hoạt liên tục **Thiên Lý Hành Vân** (`mỗi 250px`).

---

## [v6.47] — 2026-12-22
### Sửa lỗi cắt chữ khung đồng hồ báo Boss trên thanh công cụ (`btn_boss_badge`)
- **Đưa thời gian lên ưu tiên đầu tiên (`src/modules/boss_radar.py`):** Đổi định dạng badge thành `🔔 <đếm ngược> (<giờ ra>) · <tên boss rút gọn ≤ 18 ký tự>` (vd: `🔔 00:35 (15:40) · Trúc Đảo Huyền Quy`) để luôn nhìn rõ thời gian ngay cả khi tên Boss dài.
- **Nới rộng khung nút (`src/main.py`):** Mở rộng `btn_boss_badge` từ `maxWidth=175px` lên `145–260px` để không bị cắt icon bên trái và số giây bên phải.

---

## [v6.46.1] — 2026-12-22
### Hotfix crash khi khởi động trong `ReforgeHelperModule.__init__`
- Bổ sung `parent=None` cho `ReforgeHelperModule.__init__(self, context, parent=None)` và sửa `load_module_config` → `get_module_config` trong `src/modules/reforge_helper.py`; đã test khởi tạo thực tế toàn bộ `TuTienManagerWindow()` với đủ `7` module thành công 100%.

---

## [v6.46] — 2026-12-22
### Thêm module `🔨 Tẩy Luyện` (`ReforgeHelperModule`) — Tự dùng Tẩy Luyện Thạch đến khi ra dòng Cấp 5
- **Giải mã gói Tẩy Luyện & chỉ số trang bị (`src/packet_decoder.py`):**
  - Bắt `reforge_send` (`SEND 15 89 04 ...`), `reforge_ack` (`RECV 0x62 89 04 <00|01>`) và `gear_snapshot` (`RECV 0x5e` dạng `Weapon=...;b201=.....<stat_id>:<tier 1..5>:<val>`).
- **Module Tự Tẩy Luyện (`src/modules/reforge_helper.py`, đăng ký trong `src/modules/__init__.py` & `src/main.py`):**
  - Chỉ cần bấm tay 1 phát Tẩy Luyện Thạch lên món đồ trong game → tool tự khóa đúng gói `SEND 15 89 04` và tự nhận diện ô đồ (`b201`, `Weapon`, `Ring`...) vừa thay đổi.
  - **Cơ chế khóa nhịp 1–1 (lockstep):** mỗi lượt gửi 1 gói, bắt buộc chờ gói `RECV 0x5e` trả kết quả thật về rồi mới quyết định bấm tiếp (nhịp `550–750ms`) → tuyệt đối không bao giờ bấm đè mất dòng Cấp 5; tự chặn nếu món đồ đã có sẵn dòng đạt mục tiêu, tự dừng khi hết đá (`ACK=False`) hoặc chạm giới hạn đá tối đa, tích hợp `FeatureVerifier` (`REFORGE`).

---

## [v6.45.1] — 2026-12-22
### Hotfix crash khi khởi động do thiếu `import os` trong `src/modules/auto_helper.py`
- Bổ sung `import os` đầu file `src/modules/auto_helper.py` cho `_uyen_chests_file_path()` / `_load_uyen_map_chests()` / `_save_uyen_map_chests()`, đã test gọi trực tiếp hàm nạp tọa độ Rương Uyên và import `src/main.py` thành công.

---

## [v6.45] — 2026-12-22
### Kiểm toán log ngày `2026-12-21`: Sửa spam `BEAST_CAPTURE` (`ACK=False`) & Nâng cấp Tự tiến lại mở Rương Uyên (lưu tọa độ vĩnh viễn + chặn Farm quái cướp quyền)
- **Nâng cấp Rương Uyên trong Bích Diễm Uyên (`src/modules/auto_helper.py` → `memory/uyen_map_chests.json`):**
  - **Chặn 100% Farm quái kéo đi khi đang mở rương:** khi đang vận `2,0s` mở rương (`now < _follower_channeling_until`), nhánh `1a-ruong` khóa cứng WASD + đánh dấu `_event_active_slots` và `continue` ngay trước Farm quái → diệt triệt để lỗi `5/7` lượt `Gián đoạn (moved)` trong log ngày `2026-12-21`.
  - **Tự tiến lại mở rương trong tầm `1600px`:** thay vì chỉ mở khi đứng sát `<= 240px`, nay tự tắt tạm Tự đánh Unity (`15 81 02 01 00`), chạy thẳng (+ Shift Dash khi `> 340px`, né cổng) tới Rương Uyên chưa mở gần nhất, tới `<= 165px` dừng lại mở xong rồi tự bật lại Tự đánh (kèm chống kẹt `14s` → bỏ qua tạm `45s`).
  - **Lưu vĩnh viễn tọa độ cố định các rương (`800..807`):** nạp & tự ghi xuống `memory/uyen_map_chests.json` ngay khi học được rương mới (không mất khi khởi động lại tool).
- **Sửa lỗi spam `790` lượt `BEAST_CAPTURE` `ACK=False` (`src/modules/auto_helper.py`):**
  - Thêm bộ đếm `_beast_ack_fails[(slot_key, eid)]`: sau `3` lần liên tiếp server trả `ACK=False` trên cùng 1 `eid` (thực thể không thể khế ước / đã có chủ), tự đưa `eid` đó vào blacklist `180s` và ngừng dí theo.

---

## [v6.44] — 2026-12-21
### Sửa lỗi nghiêm trọng: Tự đăng nhập đứng im sau lần thử đầu tiên khi server bảo trì dài (1 tiếng)
- **Nguyên nhân (đã đối chiếu `diag_20261221.log` `07:29:38 → 10:55:48`):**
  - Khi rớt mạng lúc `07:29:38`, `schedule_auto_reconnect()` và `reload_game()` trong `src/game_slot_widget.py` **không reset `self._in_world = False`**.
  - Vì server đang bảo trì nên không gửi gói `login_ready` → `self._in_world` vẫn kẹt là `True` → cả `_on_auto_login_timed_out` lẫn Watchdog Treo Đêm 90s (`_on_ddos_watchdog_tick`) đều thấy `not self._in_world == False` nên bỏ qua không hẹn tải lại lần 2 (`40s → 75s → 120s`), khiến cả 3 acc đứng im 3,5 tiếng.
- **Khắc phục (`src/game_slot_widget.py`):**
  - Reset `self._in_world = False` ngay trong cả `schedule_auto_reconnect()` lẫn `reload_game()`, reset `_manual_login_canceled = False` và khởi động lại `_ddos_watchdog_timer` khi `reload_game()` → đảm bảo tự thử lại bền bỉ xuyên suốt bảo trì 1–3 tiếng cho đến khi vào lại thế giới.

---

## [v6.43] — 2026-12-21
### Giãn nhịp người thật cho Tự chơi Linh Đang & Khóa cứng vùng xanh HUD thanh kéo cá (diệt tận gốc bụi tre `y=138`)
- **Giãn nhịp Tự chơi Linh Đang (`src/modules/fishing_helper.py`):**
  - Nguyên nhân `v6.42` bấm chuẩn `6/6` nhưng vẫn hụt (`02:56:15 → 02:56:17`): tổng thời gian hoàn thành chỉ `3,2s` và có 2 nhịp bấm chuông 3 & 2 cách nhau đúng `46ms` (`L5534 → L5535`), nhanh vượt tốc độ tay người (`6,4–9,3s`) nên bị server từ chối.
  - Khắc phục: thêm khoảng nghỉ toàn cục giữa 2 lần bấm bất kỳ **`0,76 – 0,98s`** (tự bỏ qua chuông trùng nhịp thứ 2 giống tay người) + trễ phản xạ ngẫu nhiên **`55 – 105ms`** khi vòng sáng lóe → tổng thời gian `6` nhịp đạt tự nhiên **`~6,0 – 7,5s`**.
- **Diệt tận gốc lỗi nhận nhầm bụi tre `y=138 g=[340..368]` làm khóa `prev_g_mid` sai ngay frame đầu (`src/modules/fishing_helper.py`):**
  - Thu hẹp khung quét thanh kéo về đúng vị trí HUD giữa màn hình (`bar_x0 = 32%`, `bar_x1 = 65%`), bắt buộc dải xanh lá nằm gọn trong `[37%..59%]` và rộng `>= 36px` (`8px` cho Mini), nâng trọng số dải xanh `best_cnt * 6`.

---

## [v6.42] — 2026-12-21
### Sửa 2 lỗi: Linh Đang bấm sớm `t=45ms` trước khi khung mở & Phao kẹt ở rìa trái vùng xanh
- **Sửa lỗi Linh Đang bấm trúng `6/6` nhưng vẫn hụt (`src/modules/fishing_helper.py`):**
  - Nguyên nhân: ngay `45ms` sau `bite_delay` (khi khung tối Linh Đang chưa kịp hiện), chữ vàng nền map `"Vạn Ngư Linh Tùng"` (`101–175 px`) ở ô chuông 3 kích hoạt 1 nhịp bấm giả `press=3` (và 1 nhịp nữa khi khung vừa đóng), khiến gói `15 9e 02` gửi lên server có dấu thời gian bất hợp lệ (`7` sự kiện thay vì `6`).
  - Khắc phục: chờ `elapsed >= 0.45s` + yêu cầu ít nhất `1` frame nền tối sạch (`ld_armed = True`) trước khi cho bấm; giới hạn trần `gold_hi = 55` (`14` cho Mini) để loại 100% chữ vàng nền map; tự khóa sau khi đủ `6` nhịp bấm (`ld_press_count < 6`).
- **Sửa lỗi kéo cá bị kẹt rìa trái vùng xanh (`src/modules/fishing_helper.py`):**
  - Nguyên nhân: khi phao đè đúng rìa trái vùng xanh (`n ≈ 453`), viền đen quanh phao (`~10px > max_track_gap=6px`) làm đứt đường dò về đầu đỏ trái → rớt sang dòng bụi tre giả `y=138 g=[340..368]` và giật `REL/HOLD` tại chỗ.
  - Khắc phục: tăng `max_track_gap = 6` (`12px`), cho phép viền tối phao (`r,g <= 42, b <= 52`) đi qua lòng thanh, và thêm khóa chống nhảy vùng xanh giả (`abs(g_mid - prev_g_mid) > 45px`) trong `reeling`.

---

## [v6.41] — 2026-12-21
### Thêm chế độ `🐋 Tự Kéo Cá Kình` (Tuyết Kình) đa cửa sổ không xung đột với Câu Cá
- **Nhận diện thanh Kéo Cá Kình (`src/modules/fishing_helper.py` → `analyze_ca_kinh_roi`):**
  - Quét vùng trên-giữa `(0.26, 0.22, 0.40, 0.10)`, yêu cầu dải xanh lá nằm lọt trong lòng xanh đen liền mạch (`navy_cnt >= min_navy`, `bar_w` trong `[42%..92%]` ROI) để loại bỏ 100% nhiễu cây cối/bụi tre, bắt chính xác kim phao trắng dọc kèm lọc liên tục tọa độ kim.
- **Điều khiển bám vùng xanh di chuyển & chống xung đột phím:**
  - Thêm nút **`🐋 Tự Kéo Cá Kình`** ngay trong tab Câu Cá (bật độc lập hoặc bật song song với Câu Cá, dùng chung danh sách 1–4 cửa sổ).
  - Khi chưa thấy thanh kéo chỉ quét nhẹ `5Hz` (`200ms`); ngay khi thấy thanh Kéo Kình chuyển sang **`30Hz` (`33ms`)**, tự **nhường 100% quyền phím `Space` từ Câu Cá thường**, dự đoán kép cả đà kim (`vel_n`) lẫn tốc độ trượt vùng xanh (`vel_g`), và giữ cơ chế tự bồi phím đối xứng 2 chiều (`HOLD!/REL!` sau `160ms`).
  - Khi thanh Kéo Kình biến mất (`>= 0.65s`), nhân vật tử vong, bỏ chọn hoặc tắt nút → cưỡng bức nhả `Space` (`force=True`) ngay lập tức để đánh boss bình thường không kẹt phím.

---

## [v6.40] — 2026-12-21
### Sửa lỗi kẹt phím `Space` kéo max lực (`Dây căng quá! Nhả ra`)
- **Nguyên nhân (`v6.39`):** Listener `window.blur` trong `src/ws_hook.py` reset `__spaceHeld = false` mà không gửi `keyup`, khiến lệnh nhả `Space` (`set_space_key_bg(False)`) ngay sau pha giật `bite_delay` bị bỏ qua và Unity giữ chặt `Space` kéo kịch phải đến đứt dây.
- **Khắc phục (`src/ws_hook.py`, `src/modules/fishing_helper.py`):**
  - Gỡ listener `blur` reset ngầm `__spaceHeld` trong `src/ws_hook.py`.
  - Cưỡng bức gửi `set_space_key_bg(False, force=True)` khi nhả `bite_delay` và khi chuyển vào `reeling / cooldown / waiting / challenge_wait`.
  - Nâng cấp cơ chế tự bồi phím trong `reeling` thành **đối xứng 2 chiều (`160ms`)**: `HOLD!` nếu đang giữ mà kim vẫn tụt trái, và `REL!` nếu đang nhả mà kim vẫn vọt phải.

---

## [v6.39] — 2026-12-21
### Sửa lỗi mất phím `Space` khi chuyển cửa sổ mini-game & Thêm tính năng Tự chơi Linh Đang (`1/2/3`)
- **Sửa triệt để lỗi cửa sổ A không kéo được cá sau khi cửa sổ B nhận focus mini-game (`src/ws_hook.py`, `src/game_slot_widget.py`, `src/modules/fishing_helper.py`):**
  - Nguyên nhân: khi cửa sổ A mất focus (`window.blur`), Unity WebGL tự nhả phím `Space` bên trong game, nhưng cờ chống lặp ở cả Python (`_last_bg_space`) lẫn JS (`__spaceHeld`) vẫn giữ `True` nên `set_space_key_bg(True)` bị bỏ qua, kim tụt kịch trái gây hụt cá.
  - Khắc phục 3 lớp: (1) JS lắng nghe `window.blur` để reset `__spaceHeld = false` và hỗ trợ tham số `force`; (2) `set_mini_mode` & lúc vào `reeling` tự reset `_last_bg_space = False`; (3) Trong `reeling`, nếu đang `HOLD` mà kim vẫn tụt trái (`v <= 0`, `needle < g_mid`) quá `180ms` sẽ tự gửi bồi `set_space_key_bg(True, force=True)` (ghi nhãn `HOLD!` trong log).
- **Thêm tính năng Tự chơi Mini-game Linh Đang (`mg_type & 8`, bấm nền `1/2/3`):**
  - Thêm hàm `analyze_linh_dang_roi(img)` quét dải ROI nhỏ `(0.40, 0.56, 0.20, 0.07)` bắt **cạnh lên (rising edge)** của vòng sáng vàng-trắng lóe tại 3 vị trí cố định trên số `1 · 2 · 3` (đã xác thực `0` báo giả trên `24/24` khung nền thực tế, hoạt động trên cả cửa sổ chính lẫn Mini/2×2 với ngưỡng thích ứng).
  - Bấm nền `tap_skill_key_bg("1"|"2"|"3")` với hồi chiêu `380ms/chuông` chống bấm đúp, không cướp màn hình chính khi chỉ có Linh Đang (`mg_type == 8`).
  - Thêm checkbox **`🔔 Tự chơi Linh Đang (bấm 1/2/3)`** (mặc định bật) trong bảng Câu Cá, ghi log từng nhịp bấm (`LINH_DANG`) vào `memory/logs/fishing_YYYYMMDD.log`, và gỡ chụp mẫu 4 ảnh `linhdang_f1..f4.png`.

---

## [v6.38] — 2026-12-20
### Sửa triệt để 2 lỗi CV thanh kéo cá (`4/4` ảnh lỗi thực tế) & chuẩn bị chụp mẫu tự chơi Linh Đang (`mg_type = 8`)
- **Khóa biên thanh kéo theo lòng xanh đen + 2 đầu đỏ (`src/modules/fishing_helper.py` → `analyze_fishing_roi`):**
  - Bắt buộc dải xanh lá phải có lòng xanh đen (`b - r >= 15`) và **cả 2 đầu đỏ trái–phải** liền mạch, dừng `[bar_l..bar_r]` đúng mép ngoài vùng đỏ → loại bỏ 100% lỗi nhận nhầm bụi tre xanh (`235005_CS11_missed.png` trả `has_bar=False`) và lỗi cánh trắng nhân vật ngoài mép phải (`x = 674`) làm nhảy kim giả trên cả 3 ảnh `Megumi_missed.png` (`needle = 393.5..395.5` chính xác 100%).
  - Thêm bộ lọc liên tục tọa độ kim (`prev_needle_x`, bỏ qua mọi bước nhảy vô lý `> max(90px, 35% bar)` trong 1 frame).
- **Nhận diện & chụp mẫu mini-game mới `Linh Đang` (`mg_type = 8`):**
  - Thêm `8: "🔔 Linh Đang (Bấm 1/2/3 khi chuông chạm đáy)"` vào `_describe_minigame_mask`.
  - Tự động lưu 4 ảnh liên tiếp (`linhdang_f1..f4.png` cách nhau `400ms`) vào `memory/logs/fishing_debug/` khi gặp Linh Đang để hiệu chuẩn chính xác tọa độ/màu chuông cho bộ tự chơi Linh Đang bấm phím `1/2/3`.

---

## [v6.37] — 2026-12-20
### Thêm tính năng Tự mở Rương Uyên trong map Bích Diễm Uyên (phục vụ treo máy, tích hợp trong `☁ Sự kiện`)
- **Giải mã bitmask Rương Uyên & trạng thái vận (`src/packet_decoder.py`):**
  - Thêm opcode `0xC4` (`RECV c4 <avail_mask> <opened_mask>`) → xuất `uyen_map_chests` (bit `i` ứng với Rương Uyên `eid = 800 + i`, xác thực từ `#248.10` `c4 06 08` & `#990.11` `c4 02 0c` trong `ws_Megumi_G1S1_20261220_233053.json`).
  - Bắt cờ gián đoạn `uyen_map_chest_interrupt` (`RECV 0x51`: `"Bị đánh trúng / Di chuyển nên dừng mở Rương Uyên"`).
- **Tự mở Rương Uyên ngay khi vào tầm (`src/modules/auto_helper.py`, `src/main.py`):**
  - Tích hợp trong `☁ Sự kiện` (`want_event`), tự kích hoạt ở map **Bích Diễm Uyên (`map_id = 80`)** hoặc mọi map có gói `0xC4`, vẫn nhường ưu tiên tuyệt đối cho Né Boss (`1A/1B`) & Tự bắt Linh Thú.
  - **Nhận diện & tự học tọa độ rương:** khởi tạo sẵn 2 tọa độ đã bắt (`#802 = (480, 2400)`, `#803 = (2848, 3062)`) và tự động học thêm tọa độ các rương khác (`800..807`) ngay khi `0x5c` kích hoạt; đối với rương chưa học tọa độ, tự dò nhẹ `SEND 0x13 <zz(eid)>` khi di chuyển `>= 90px` (không spam).
  - **Chống hủy mở rương khi đang treo máy:** khi mở rương (`2.0s`), tool tự thả WASD, tạm tắt Auto-Combat Unity (`15 81 02 01 00`) để nhân vật không tự bước đi gây `"Di chuyển nên dừng mở Rương Uyên"`, và **tự khôi phục Auto-Combat (`15 81 02 01 02`)** ngay khi mở xong (`0x5c state=2`), bị gián đoạn (`state=1`), hoặc quá hạn an toàn `3.2s`.
  - Tích hợp tự đối chiếu kết quả qua `FeatureVerifier` (`RUONG_UYEN`).

---

## [v6.36] — 2026-12-20
### Thêm tính năng Tự dí theo & Khế Ước Linh Thú ngay lập tức (tích hợp trong `☁ Sự kiện`)
- **Giải mã Linh Thú hoang dã & kết quả bắt (`src/packet_decoder.py`):**
  - Nhận diện chính xác Linh Thú bắt được từ cặp `RECV 0x49` (`eid 900000..909999`, `kind < 900`) + `RECV 0xb5` (`b5 01 <zz(eid)>`) → xuất `wild_beasts`, đồng thời theo dõi tọa độ realtime 10Hz qua `RECV 0x46`.
  - Bắt `beast_capture_ack` (`RECV 0x62 82 06 <00|01>`) và `beast_capture_msg` (`RECV 0x51`: thành công / đã bị bắt hoặc chạy / không đủ phù khế ước / túi thú đầy).
- **Tự dí theo & ném Phù Khế Ước trong `☁ Sự kiện` (`src/modules/auto_helper.py`, `src/main.py`):**
  - Đặt ở ưu tiên cao nhất trong nhánh `want_event` (vẫn nhường Né Tuyệt Sát/AoE Boss): khi thấy Linh Thú trong `1800px`, lập tức chạy đuổi (+ Shift Dash khi `> 340px`, né cổng dịch chuyển), áp sát `<= 220px` gửi ngay **`SEND 15 82 06 02 <zz(8400)> <zz(eid)>`** (khớp byte 100% với gói `#766` trong `ws_Megumi_G1S1_20261220_230704.json`).
  - **Chỉ tạm dừng bắt thú** trên acc đó khi hết Phù Khế Ước hoặc Túi Linh Thú đầy (kèm Toast cảnh báo), đồng thời tự đối chiếu kết quả qua `FeatureVerifier` (`BEAST_CAPTURE`).

---

## [v6.35] — 2026-12-20
### Hàng đợi Mini-game đa cửa sổ, Log Câu Cá (kèm phán đoán hình ảnh CV & ảnh ROI lỗi) và Hệ thống Tự Đối Chiếu Kiểm Định (`FeatureVerifier`)
- **Hàng đợi Mini-game câu cá đa cửa sổ (`src/modules/fishing_helper.py`):**
  - Thêm `_mg_focus_queue`: khi 2 hoặc 3 cửa sổ cùng ra Mini-game một lúc, tab ra trước giữ màn hình chính cho bạn thao tác, các tab sau xếp hàng (`Chờ lượt #2`, `#3`) **tuyệt đối không cướp màn hình giữa chừng**; ngay khi tab đầu xong Mini-game, tool tự động bật tab kế tiếp lên màn hình chính.
- **Nhật ký Câu cá chuyên sâu + Lưu ảnh ROI lỗi (`src/modules/fishing_helper.py`):**
  - Ghi log riêng theo ngày vào `memory/logs/fishing_YYYYMMDD.log`: đầy đủ mọi chuyển trạng thái, gói `0x5e`, và phán đoán hình ảnh CV trong pha `reeling` (`roi`, `bar_y`, vùng xanh `[g_left..g_right]`, `needle`, `pred`, vận tốc `v`, lệnh `HOLD/REL` mỗi `250ms` hoặc khi đảo lệnh).
  - Tự lưu ảnh PNG vùng ROI nhỏ (`~5KB`, tự xoay giữ tối đa 40 ảnh) vào `memory/logs/fishing_debug/` mỗi khi xảy ra `no_bar` sau `0.85s` hoặc hụt cá trong lúc kéo.
- **Hệ thống Tự Đối Chiếu Kết Quả Đầu–Cuối (`src/feature_verifier.py` → `memory/logs/verify_YYYYMMDD.log`):**
  - Theo dõi chuỗi `BEGIN -> STEP -> ACK -> PASS / FAIL / TIMEOUT` cho các chức năng cốt lõi:
    - **`MARKET_BUY`** (`market_scanner.py`, `packet_decoder.py`, `main.py`): khớp bộ lọc → gửi `15 da 01 03` → nhận `62 da 01` ACK → đối chiếu tên & loại vật phẩm về túi (`0x51`).
    - **`FISHING`** (`fishing_helper.py`): `CAST` → `CAST_ACK` → `BITE` → `REEL_START` → `CAUGHT/MISSED/NO_BAR/TIMEOUT`.
    - **`TAN_VAN`** (`auto_helper.py`, `packet_decoder.py`, `main.py`): `Bi văn` + `K= opts` → gửi `0x13` → đối chiếu `Phù văn ... sáng rực`.
    - **`AUTO_LOGIN`** (`game_slot_widget.py`): `LOGIN_READY` → `CHAR_SELECT` → `in_world` (`PASS`) hoặc `FAIL/TIMEOUT`.

---

## [v6.34] — 2026-12-20
### Sửa dứt điểm lỗi Auto-Login không đăng nhập được trên cửa sổ Mini (kể cả khi mất kết nối lúc treo máy)
- **Nguyên nhân (`src/game_slot_widget.py`, `src/auto_login.py`):**
  - Chế độ thu nhỏ canvas `"mini"` (`transform: scale(0.296)` + override `getBoundingClientRect()`) chạy ngay từ màn hình Đăng nhập/Chọn nhân vật, làm nút tím `"Vào lại tài khoản"` thu nhỏ dưới ngưỡng dò pixel và lệch tọa độ click của `AutoLogin`.
- **Khắc phục:**
  - Khóa `_apply_effective_zoom()`: **CHỈ** bật `"mini"` canvas mode khi nhân vật đã thực sự vào thế giới (`self._in_world == True`) và `AutoLogin` không chạy. Khi mở game mới hoặc bị disconnect quay về màn hình đăng nhập (`login_ready`), tự động trả canvas về `"normal"` (100%, tọa độ thật) để `AutoLogin` đăng nhập lại thành công 100%, rồi tự chuyển lại về `"mini"` ngay khi vào game.
  - Tinh chỉnh ngưỡng chiều cao nút tối thiểu trong `AutoLogin` (`min_bh = 4` khi `ih < 320`) để dò chuẩn nút `"Vào lại tài khoản"` và `"Vào game"` ngay cả trên khung Mini `284×203`.

---

## [v6.33] — 2026-12-20
### Bấm 1 chạm chuyển cửa sổ Mini lên màn hình chính + Nâng cấp Câu cá Đa Cửa Sổ song song
- **Mini Click-to-Focus (`src/game_slot_widget.py`):**
  - Thêm lớp phủ trong suốt `mini_click_overlay` đè trên khung game khi ở chế độ Mini (`_is_mini and _is_open`): chặn click nhầm vào game, hiện viền sáng nhẹ khi di chuột, và **bấm vào bất kỳ đâu trên màn hình Mini sẽ lập tức đưa tài khoản đó lên màn hình chính** (giống hệt bấm tên trên thanh tab).
- **Câu cá Đa Cửa Sổ song song (`src/modules/fishing_helper.py`):**
  - Thay dropdown 1 tab thành lưới **checkbox 2×2 chọn nhiều cửa sổ câu cùng lúc** (`target_slot_keys`, tự chuyển đổi từ cấu hình cũ; cho phép tick thêm/bỏ bớt cửa sổ ngay cả khi đang chạy).
  - Tách máy trạng thái độc lập cho từng cửa sổ (`_sessions[slot_key]`): lệch pha quăng cần tự nhiên (`0.0s, 0.35s, 0.70s...`), các pha chờ chạy 100% qua WebSocket (~0% CPU), chỉ chụp thanh kéo cá trong 5–8s lúc `reeling` (kèm tự đẩy FPS tạm thời `boost_fps_temporarily(2.0)` và tinh chỉnh `analyze_fishing_roi` cho khung nhỏ `2×2` / `Mini`).
  - Xử lý độc lập từng acc: acc nào hết mồi / tử vong chỉ dừng riêng acc đó; acc nào gặp Mini-game sẽ báo chuông + Toast (+ tùy chọn tự bật lên màn hình chính) trong khi các acc khác tiếp tục câu bình thường.

---

## [v6.32] — 2026-12-20
### Thêm tính năng Tự động trả lời Cổ Bi Tàn Văn (100% WebSocket)
- **Giải mã trạng thái 3 phù văn trên mặt đất (`src/packet_decoder.py`):**
  - Bắt chuỗi `K=...<map>_<bia>_<expire>_<elem>_<qtype>_<opt0>_<opt1>_<opt2>` từ `RECV 0x5e` → xuất `tan_van_state` chứa 3 lựa chọn phù văn `opts` ứng với `eid = 610, 611, 612`.
- **Tự gửi tương tác chạm phù văn đúng (`src/modules/auto_helper.py`, `src/main.py`):**
  - Kết hợp `tan_van_riddle` (`RECV 0x51`) + `tan_van_state` (`RECV 0x5e`) → tra chỉ số đáp án trong `opts` (`0=Kim, 1=Hỏa, 2=Thủy`, tạm map `3=Mộc, 4=Thổ`), khóa di chuyển `2.8s` chống hủy vận, đợi tự nhiên `0.7–1.15s` rồi tự gửi `SEND 0x13 <zz(610 + idx)>` (`13 c4/c6/c8 09`).
  - Ghi log chi tiết `[TAN_VAN]` vào `diag_YYYYMMDD.log` để kiểm chứng thêm khi gặp câu hỏi Mộc/Thổ.
  - Kiểm thử khớp 100% (`eid=611`) trên cả 2 file ghi thực tế của CS11 (`141239.json` & `202108.json`).

---

## [v6.31] — 2026-12-20
### Sửa dứt điểm buffer `<canvas>` Unity WebGL trên thanh Mini (`getBoundingClientRect`)
- **Phát hiện từ `[MINI_UI]`:** `win=[959, 686]` và `cw=959, ch=686` đã đúng, nhưng Unity WebGL (Emscripten) gọi `canvas.getBoundingClientRect()` (trả về kích thước **sau** `transform: scale(0.296)` là `284×203`) để gán `canvas.width/height`!
- **Khắc phục (`src/ws_hook.py`):** Override `Element.prototype.getBoundingClientRect` riêng cho `#unity-canvas` khi `__tutienCanvasMode === "mini"` trả về kích thước trước khi thu (`r.width / scale`, `r.height / scale` ≈ `959×686`), giúp Unity render đúng buffer `959×686` và GPU thu tỷ lệ mượt vào khung Mini `284×203`.

---

## [v6.30] — 2026-12-20
### Sửa tận gốc lỗi `canvas.width` theo `window.innerWidth` trên thanh Mini (dựa trên log `[MINI_UI]`)
- **Phát hiện từ `[MINI_UI]`:** Log cho thấy `cw=959, ch=686` nhưng `bw=284, bh=203` trùng khít `win=[284, 203]` — chứng minh game đọc `window.innerWidth`/`window.innerHeight` để đặt buffer vẽ `<canvas>` và bố cục HUD!
- **Khắc phục (`src/ws_hook.py`):** Override getter `window.innerWidth` và `window.innerHeight` khi `__tutienCanvasMode === "mini"` trả về kích thước ảo `innerWidth / scale` (~`960×686`), rồi phát `resize` để game render buffer thật `960×686` và GPU thu tỷ lệ đều xuống khung Mini. Khi phóng to (`normal`) lập tức trả về giá trị gốc 100%.

---

## [v6.29] — 2026-12-20
### Sửa dứt điểm lỗi vỡ UI thanh Mini (tắt xung đột `low_gpu` + scale thật `#unity-canvas`) + Thêm log `[MINI_UI]`
- **Nguyên nhân thực sự (`src/ws_hook.py`, `src/game_slot_widget.py`):**
  - Chế độ tiết kiệm GPU (`__tutienSetLowGpu(true)`) vẫn chạy trên các ô Mini (`CS11`, `MintTea`), đặt `cv.style.width = "50%"` (còn ~`132px`) rồi `transform: scale(2)`, làm toàn bộ HUD Unity WebGL bị phóng to 2× và ép chụm vào nhau, đồng thời vô hiệu hóa `setZoomFactor()`.
- **Khắc phục:**
  - Thêm `window.__tutienSetCanvasMode(mode, scale)` trong `src/ws_hook.py`: ở chế độ `"mini"`, đặt `#unity-canvas` thành `width = (100/s)%` (~`960px` thật), `height = (100/s)%`, `transform: scale(s)` (thu đều bằng GPU) và phát `resize` cho Unity render đúng tỷ lệ gốc 100%.
  - Khóa `set_perf_profile`: tuyệt đối không bật `low_res` (`50% + scale(2)`) khi `self._is_mini == True`.
  - Gắn log chẩn đoán `[MINI_UI]` ghi trực tiếp vào `memory/logs/diag_YYYYMMDD.log` (kích thước cửa sổ, `scale`, `canvas.clientWidth/Height`, `canvas.width/height`, `dpr`) để truy vết tức thì nếu cần tinh chỉnh thêm.

---

## [v6.28] — 2026-12-20
### Sửa triệt để lỗi Qt WebEngine tự reset `zoomFactor` về 1.0 sau khi tải trang trên thanh Mini
- **Nguyên nhân (`src/game_slot_widget.py`):** Khi mở game trên ô đang ở chế độ Mini, `setUrl()` điều hướng sang `bathoangluc.online` làm Qt6 WebEngine tự reset `zoomFactor` về `1.0` sau `loadFinished`, khiến toàn bộ chữ/HUD trên CS11 & MintTea vẫn giữ kích thước 100% và chồng lên nhau.
- **Khắc phục:** Ép áp lại `_apply_effective_zoom(force=True)` trên cả `QWebEnginePage` + `QWebEngineView` tại `_on_load_finished()` (kèm mốc `+250ms`, `+1000ms`), `on_login_stage("in_world")` và `set_mini_mode()`, đồng thời phát `window.dispatchEvent(new Event('resize'))` để game cập nhật lại bố cục ngay lập tức.

---

## [v6.27] — 2026-12-20
### Sửa dứt điểm lỗi méo / đè HUD trên thanh cửa sổ Mini bên phải
- **Tự động thu phóng viewport ảo theo bề rộng Mini (`src/game_slot_widget.py`):**
  - Thêm `_apply_effective_zoom()` và `resizeEvent()`: khi ô nằm trên thanh Mini (`_is_mini=True`), tự động đặt `QWebEngineView.setZoomFactor(clamp(w / 960, 0.25, 0.45))` (~`0.27–0.30`), giúp trình duyệt cấp viewport ảo ~`960px` cho game để toàn bộ HUD (avatar, bản đồ nhỏ, thanh máu, thanh câu cá) giữ đúng tỷ lệ gốc, không còn đè chồng lên nhau.
  - Nới nhẹ bề rộng thanh Mini từ `215–255px` → `250–290px` cho dễ quan sát; khi bấm phóng to lên màn hình chính (`set_mini_mode(False)`), lập tức khôi phục đúng mức zoom `100%` (hoặc mức người dùng đã chọn).

---

## [v6.26] — 2026-12-20
### Sửa dứt điểm lỗi mất thông báo `RECV 0x51` (Câu cá, Lò đan, Nổ hũ, Thiện duyên, Quà Boss)
- **Nguyên nhân gốc rễ (`src/packet_decoder.py`):**
  - Ở bản v6.24, hàm tĩnh `_solve_tan_van_riddle()` bị chèn nhầm vào **giữa thân hàm `_check_toast_51_flags()`** (dòng 1016–1053), khiến toàn bộ ~280 dòng xử lý `RECV 0x51` phía sau `return None` trở thành **dead code không bao giờ chạy** (làm mất toàn bộ thông báo cá câu được, hụt cá, hết mồi, lò đan, Thiện duyên, Hộ đạo, Thiên Cơ Chỉ Lộ, Quà Boss và Nổ hũ).
- **Khắc phục & kiểm tra toàn diện (`src/packet_decoder.py`):**
  - Di chuyển `_solve_tan_van_riddle()` ra ngoài thân `_check_toast_51_flags()` đúng vị trí (sau dòng 1331).
  - Đổi `b"".join(text_subs)` → `b"\n".join(text_subs)` khi ghép nhiều gói con `0x51` trong `0xde` để không bị dính ký tự `'Q'` (`0x51`) của gói kế tiếp và chấm dứt đếm trùng 2 lần cùng 1 con cá.
  - Quét AST toàn bộ `27/27` file Python trong `src/`: xác nhận **0 khối dead code** còn sót lại.

---

## [v6.25] — 2026-12-20
### Cắt đứt 100% overlap Đánh Boss ↔ Theo Đội Trưởng, sửa lặp vòng trail & lỗi crash `packet_decoder`
- **Tách rạch ròi quyền điều khiển Đánh Boss và Theo Đội Trưởng (`src/modules/auto_helper.py`):**
  - Thêm tập `_boss_active_slots` (reset đầu mỗi tick 70ms): bất kỳ khi nào Boss Freeze, Boss Return, Né Tuyệt Sát (1A), Né AoE nặng (1B) hoặc `active_ult_hold` đang điều khiển một ô, `_tick_follow_leader()` **nhường quyền 100%** trong tick đó thay vì ghi đè phím WASD ngược chiều.
  - Khóa cứng **Ưu tiên 3 (Đánh Boss / giữ cự ly)** chỉ chạy khi `want_fboss` (`not following_now`), sửa lỗi dòng 4835 `if want_fboss or want_dodge:` khiến CS11 bị giằng lên–xuống 17 lần/10s khi bật đồng thời `Theo ĐT` và `Né / Theo Boss` (chứng minh qua `ws_CS11_G1S2_20261220_152435.json`). Logic Đánh Boss khi tắt `Theo ĐT` giữ nguyên **100% không đổi**.
- **Nâng cấp Theo Đội Trưởng — chạy thẳng mặc định & giảm delay tab phụ (`src/modules/auto_helper.py`):**
  - Mặc định chạy **thẳng tới tọa độ hiện tại của Đội trưởng `(lx, ly)`** ở mọi khoảng cách; chỉ kích hoạt bám `_leader_trail` trong `2.5s` khi phát hiện bị kẹt vật cản (`>= 0.45s`), kết hợp **cắt tỉa vòng lặp (loop-pruning `<= 180px`)** khi Đội trưởng quay đầu và chọn điểm mới nhất quanh Follower (`160..450px`).
  - Bỏ `click_canvas_frac_bg` khỏi pha gỡ kẹt Theo ĐT (tránh click-to-move của Unity kéo ngược phím WASD).
  - Thêm **Dash Hold `0.30s`** (`_follower_dash_hold`) và kiểm tra thẳng hướng (`align_dot >= 0.70`, `dist > 480px`) để chống quay đầu 180° sau Dash; gọi `boost_fps_temporarily(2.0)` khi tụt xa `> 300px` để giảm độ trễ `0x09` trên cửa sổ thu nhỏ bên phải.
- **Sửa lỗi crash ngầm rơi gói tin (`src/main.py`):**
  - Sửa `self.packet_decoder` → `self.decoder` tại dòng 907 (chấm dứt 517 lỗi `AttributeError` trong `diag_20261220.log` làm ngắt ngang `_on_ws_packet_decoded` trước khi đẩy dữ liệu sang `AutoHelper`).

---

## [v6.24] — 2026-12-20
### Sửa dứt điểm lỗi delay & quay đầu 180° khi Theo Đội Trưởng + Thêm bộ giải Cổ Bi Tàn Văn
- **Sửa Theo Đội Trưởng (`src/modules/auto_helper.py`):**
  - Giải quyết triệt để lỗi **`31–34%` cú Dash (`~230px`) bị quay đầu 180°** sau khi đáp (bắt từ `ws_CS11_G1S2_20261220_134953_p01.json` & `135853.json`):
    - Thêm **forward-skip** trên `_leader_trail` (tăng bán kính ăn điểm `115px → 185px`, tự bỏ qua mọi điểm đã vượt qua phía sau lưng bằng tích vô hướng `dot <= 0`).
    - Ngay sau mỗi cú Dash, tự bỏ qua mọi dấu chân trong `280px` để không bao giờ chạy lùi về điểm vừa Dash qua.
    - Đi thẳng tới Đội trưởng khi `dist_to_leader <= 420px` (chỉ bám trail khi xa hơn).
    - Tự reset `_leader_trail` khi Đội trưởng nhảy đột ngột `> 650px` (tele / rời phụ bản / hồi sinh cùng map).
    - Hạ ngưỡng bắt đầu chạy từ `150px → 105px` (giữ dừng `<= 75px`) để giảm delay phản xạ.
- **Bộ giải Ngũ Hành Cổ Bi Tàn Văn (`src/packet_decoder.py`, `src/main.py`):**
  - Bắt `Bi văn: "..."` từ `RECV 0x51` và giải đủ 4 dạng Ngũ Hành (`... sinh X?`, `X sinh ...?`, `... khắc X?`, `X khắc ...?`) → xuất `tan_van_riddle`, ghi log `[Tầm Kinh]` và bắn **Toast đáp án chữ to** ngay khi mở bia (12s).

---

## [v6.23] — 2026-12-20
### Thêm tính năng Tự mua Linh Văn Đỏ trên Sạp cá nhân (Hoán Bảo Đài)
- **Giải mã & xác thực giao thức mua đồ lẻ (`src/packet_decoder.py`, `src/main.py`):**
  - Bổ sung field `flag` (`0` = Linh Thạch) vào `_parse_stall_listings_0x81` (`RECV 0x81 01`).
  - Bổ sung `stall_buy_ack` (`RECV 0x62 da 01 <00|01>`) để xác nhận mua thành công/thất bại.
  - Đồng bộ `spirit_stones` của từng acc sang `MarketScannerModule` để kiểm tra ngưỡng `Giữ LT`.
- **Giao diện & logic tự mua an toàn (`src/modules/market_scanner.py`):**
  - Thêm hàng `🛒 Tự mua LVĐ` (mặc định TẮT) + dropdown chọn **`Acc mua`** (nhân vật dùng Linh Thạch) + ô **`Giữ LT`** (ngưỡng Linh Thạch tối thiểu giữ lại) + nút làm mới `↻`.
  - Gửi đúng gói đã xác thực `SEND 0x15 da 01 03 <zz(listing_id)> <zz(0)> <zz(price)>` (khớp byte 100% với `#92` trong `ws_Megumi_G1S1_20261219_130622.json`).
  - Khóa an toàn tuyệt đối: chỉ mua **Linh Văn Đỏ (`7700..7799`)**, `flag == 0` (Linh Thạch), khớp Watchlist & **bắt buộc `max_price > 0`**, `0 < price <= max_price`, chống mua trùng bằng `_bought_lids`.

---

## [v6.22] — 2026-12-18
### Gỡ bỏ tính năng tự chơi Mini-game Câu cá (Thủy Tiễn / Linh Hoàn / Ngư Ảnh)
- **Gỡ bỏ hoàn toàn nhánh `AUTO_MG` trong `challenge_wait` (`src/modules/fishing_helper.py`):**
  - Khi gặp mini-game câu cá, tool nhả Space đứng chờ người chơi tự thao tác (không tự click D-pad / bấm Space / bấm bóng cá nữa); sau khi xong mini-game tự động quay lại kéo cá (`reeling`) hoặc thả cần tiếp (`cooldown`).

---

## [v6.21] — 2026-12-18
### Sửa crash `AttributeError: hp_max` & sửa triệt để lỗi Mở Rương Uyên Khích chui nhầm Cổng Uyên Môn
- **Sửa crash `AttributeError: 'CharacterState' object has no attribute 'hp_max'` (`src/modules/auto_helper.py`):**
  - `CharacterState` chỉ có `hp` (không có `hp_max`), đổi sang theo dõi `_slot_max_hp[slot_key]` để không bao giờ văng lỗi trong `_tick_boss_and_loot_movement`.
- **Sửa triệt để lỗi Mở Rương Uyên Khích chạy nhầm vào Cổng Uyên Môn (`src/packet_decoder.py`, `src/modules/auto_helper.py`):**
  - Giải mã chính xác 2 tọa độ tách biệt trong `meta` của `RECV 0x7b` (`etype=0x16`, `g=3`) từ capture [ws_Megumi_G1S1_20261218_171614.json](file:///c:/Users/Tu%20Mai/Downloads/Project%20Tu%20tien/memory/captures/ws_Megumi_G1S1_20261218_171614.json): **`c=tx.ty`** (`chest_xy` = Rương Uyên Khích) và **`m=tx.ty`** (`gate_xy` = Cổng Uyên Môn).
  - Trước đây `handle_uyen_boss_down` lấy tâm sự kiện (trùng `m=82.14` là Cổng Uyên Môn) rồi bấm `Enter` → bị hút thẳng qua Uyên Môn tới Bích Diễm Uyên.
  - Nay Pha 3 **chỉ chạy tới đúng tọa độ `c=tx.ty` (`<= 56px`)**, tự lái vòng tránh `m=tx.ty` bán kính `145px`, và **chỉ cho phép bấm `Enter` khi chắc chắn đứng gần Rương hơn Cổng Uyên (`d_gate > d_chest + 35px`)**.

---

## [v6.20] — 2026-12-18
### Boss còn dưới 5% máu → tất cả nhân vật đồng loạt tiến về chân Boss chuẩn bị nhặt đồ
- **Tính `% HP` chính xác của Boss theo thời gian thực (`src/modules/auto_helper.py`):**
  - Lưu `max_hp` trong `_realtime_bosses` và tự đối chiếu với `max_hp` chuẩn từ `0x58` (`_live_bosses`) trong `_get_live_boss_targets` để tính đúng `hp_pct` kể cả khi vào đánh Boss giữa chừng.
- **Đồng loạt áp sát chân Boss khi `0% < hp_pct < 5%` (`src/modules/auto_helper.py`):**
  - Áp dụng cho **tất cả nhân vật** (cả Đánh xa lẫn Cận chiến): tự động tiến về sát chân Boss (`<= 80px`, có hỗ trợ Shift Dash khi xa `>= 280px` và an toàn) để chờ hứng đồ ngay khi Boss ngã.
  - Vẫn giữ nguyên Ưu tiên 1A (né Tuyệt Sát) & 1B (né AoE) + lách cổng đi bộ để không bị chết oan phút chót.

---

## [v6.19] — 2026-12-18
### Sửa lỗi Megumi bị Thần Tâm Ma Tạng 1-shot & sửa 3 lỗi kẹt của Câu cá
- **Chống 1-shot trên Thần Tâm Ma Tạng (`src/modules/auto_helper.py`):**
  - Hạ biên giữ đứng yên ngoài sóng nhẫn `st=2` từ `max_ring_r1 + 18px` xuống **`max_ring_r1 + 4px`** và cấm `normal_orbit_dash` khi còn sóng nhẫn đang chờ nổ (sửa lỗi `16:04:53` đứng ở `272px` nhưng vẫn Dash ngược vào tâm `22px` ăn nhẫn `6.041` dmg).
  - Thêm bảo vệ lùi tạm cho Cận chiến khi máu tụt `< 65%` cạnh Boss (`< 235px`, vd vừa hồi sinh 50% máu ngay sát Ma Tạng Pha 3) để tránh bị 1-shot trước khi kịp hồi máu.
  - Chặn gửi **Thần Thức Tảo** khi `ch.hp == 0` (đang tử vong).
- **Sửa 3 lỗi kẹt & lệch D-pad của Câu cá (`src/modules/fishing_helper.py`):**
  - Thêm `_bar_lost_since` trong `reeling`: mất thanh kéo liên tục `>= 1.8s` (kể cả sau khi đã thấy thanh kéo) sẽ thoát ngay về `cooldown`, chấm dứt lỗi treo cứng `32s` (`REELING no_bar after 30.78s`).
  - Rút ngắn timeout `challenge_wait` khi không nhận diện thấy modal mini-game từ `18s` xuống **`6.5s`** (chuyển `reeling` nếu có thanh kéo, ngược lại về `cooldown`).
  - Thêm kiểm tra hình học D-pad chữ thập chuẩn trong `analyze_thuy_tien_roi` để không click nhầm tọa độ rác ngoài vùng D-pad.

---

## [v6.18] — 2026-12-18
### Phân tách rõ 2 chế độ đánh Boss: Đánh xa (gấp đôi khoảng cách + đứng yên hạn chế di chuyển) & Cận chiến (giữ nguyên)
- **Tách hoàn toàn 2 nhánh `CASE 1 (melee)` và `CASE 2 (ranged)` trong `src/boss_patterns.py` & `src/modules/auto_helper.py`:**
  - **CASE 2 — Đánh xa (Quạt, Trượng, Cung, Quyền, Phiên, Châm, Bút):**
    - **Gấp đôi khoảng cách** (`ideal_r = 2 × weapon_range + boss_body_r`, vùng đệm `min_r = ideal_r - 60`, `max_r = ideal_r + 70`): vd Trượng/Cung `435–565px` (Boss Thượng Giới) / `470–600px` (Toan Nghê), Quạt `395–525px`.
    - **Hạn chế di chuyển tối đa:** khi ở trong `[min_r .. max_r]` sẽ **nhả hết WASD đứng yên bắn** (không chạy vòng tròn liên tục); dùng hysteresis `_ranged_repost_mode` (`"back"` / `"approach"`) để chỉ lùi/tiến dứt khoát tới `ideal_r` rồi dừng. Vẫn giữ nguyên 100% **Ưu tiên 1A (né Tuyệt Sát)**, **1B (né AoE)** và **Côn Bằng bay/tách bom**.
  - **CASE 1 — Cận chiến (Kiếm, Liêm, Đao, Tay không):** giữ nguyên 100% khoảng cách sát (`68–120px`) và di chuyển vòng tròn liên tục quanh Boss.

---

## [v6.17] — 2026-12-18
### Tính tầm đứng Đánh xa theo MÉP THÂN Boss (`weapon_range + boss_body_r`) thay vì tâm Boss
- **Sửa tận gốc hướng tính cự ly cho vũ khí Đánh xa (`src/boss_patterns.py`, `src/modules/auto_helper.py`):**
  - Trước đây `ideal_r = nr` (`210px` tính từ **tâm Boss**), nên với các Boss thân lớn (`body_r ≈ 70–125px`), nhân vật bị ép đứng sát mép thân Boss chỉ `85–140px`.
  - Bổ sung `BOSS_BODY_RADIUS_OVERRIDES` & `get_boss_body_radius(boss_id, boss_reach)` trong `src/boss_patterns.py` (`Toan Nghê 110px`, `Tinh Long 105px`, `Chu Mẫu 125px`, `Xích/Hắc Long & Phệ Mạch 95px`, `Ma Tạng & Huyền Quy 90px`, `Côn Bằng/Bạch Trạch/Hư Không/Hải Hoàng 75px`, mặc định `max(58, min(125, reach * 1.35))`).
  - Với mọi vũ khí Đánh xa (`mode == "ranged"`): đặt `ideal_r = nr + body_r`, `min_r = ideal_r - 20px`, `max_r = ideal_r + 24px` → khoảng cách từ nhân vật tới **mép thân Boss luôn đúng ~tầm vũ khí** (vd Cung/Trượng 210px đứng `265–309px` tâm với Boss Thượng Giới, `300–344px` tâm với Toan Nghê). Giữ nguyên 100% vũ khí Cận chiến.
  - Truyền `boss_id` đồng bộ vào cả Ưu tiên 1B (Né AoE), Ưu tiên 2 (Chặn Nhặt Đồ sát Boss sống), và Ưu tiên 3 (Giữ tầm & Tách bom).

---

## [v6.16] — 2026-12-18
### Cấm Đánh xa chạy thẳng tâm & Shift Dash lao ngược vào Boss sau khi bị hất văng (`Lư Khuynh Chấn`)
- **Phân tích [ws_CS11_G1S2_20261218_130941.json](file:///c:/Users/Tu%20Mai/Downloads/Project%20Tu%20tien/memory/captures/ws_CS11_G1S2_20261218_130941.json):** Trong suốt 47s đánh Bích Diễm Toan Nghê, `v6.15` đã giữ khoảng cách thực tế `min = 248px / med = 318px` (`0% < 240px`), nhưng cứ mỗi 5–8s Boss tung `Lư Khuynh Chấn` hất văng `+700px` ra `1005–1114px`, khiến nhánh tiếp cận cũ chạy thẳng vào tâm Boss và bấm Shift Dash (`0x28`) ở `450–540px` lao ngược vào mép thân Boss (6 lần liên tiếp).
- **Sửa nhánh tiếp cận xa cho Đánh xa (`src/modules/auto_helper.py`):**
  - Không bao giờ nhắm thẳng tâm Boss: nhắm điểm tiếp tuyến trên vành `w_max_r` lệch `26°` (`0.45 rad`) theo chiều lượn để nhập vòng mượt.
  - Nâng ngưỡng `approach_dash_min` của Đánh xa từ `w_ideal_r + 225px` (`435px`) lên **`1300px`** (chỉ Dash khi chạy từ rất xa như sau hồi sinh, tuyệt đối không Dash ngược vào Boss sau mỗi cú hất văng).

---

## [v6.15] — 2026-12-18
### Triệt tiêu vòng lặp Yo-Yo quán tính, cấm Dash 1B & Nhặt Đồ kéo acc Đánh xa vào mặt Boss
- **Dứt điểm vòng lặp Yo-Yo (`430px → lao quá đà 128px → Dash ra 437px`) cho vũ khí Đánh xa (`src/modules/auto_helper.py`):**
  - Mở vùng lượn/phanh xoắn ốc của vũ khí Đánh xa lên **`w_max_r + 185px`** (~`417px` với Cung/Trượng): đoạn `w_max_r+55 .. w_max_r+185` tiếp cận dạng xoắn ốc nhẹ (`radial_pull <= 0.42`, không đâm thẳng tâm Boss), đoạn `w_max_r .. w_max_r+55` chuyển sang **phanh tiếp tuyến thuần (`radial_pull = 0.0`)** để triệt tiêu hoàn toàn ~150px quán tính trễ ở tốc độ chạy 600 px/s.
  - Hạ ngưỡng kích `urgent_ranged_back` (Shift Dash lùi khẩn cấp) từ `w_min_r - 12px` (`186px`) xuống **`max(115px, w_min_r - 60px)`** (`138px`); trong khoảng `138..w_min_r` chỉ lùi mượt bằng WASD, không tự hất văng ra `430px`.
- **Chặn Shift Dash Ưu tiên 1B (Né AoE) đâm vào bụng Boss (`src/modules/auto_helper.py`):**
  - Với vũ khí Đánh xa, cấm kích `tap_dash_bg()` trong Ưu tiên 1B nếu điểm đáp cách Boss `< min_r - 20px` (trừ khi đang né Tuyệt Sát `_is_lethal_ult`).
- **Chặn Ưu tiên 2 (`Nhặt Đồ`) kéo acc Đánh xa vào sát Boss sống (`src/modules/auto_helper.py`):**
  - Khi Boss đang sống (`in_boss_zone and not in_boss_kill_walk`), bỏ qua mọi vật phẩm rơi cách Boss `< min_r` đối với vũ khí Đánh xa (đợi Boss chết mới mở 950px gom sạch như cũ). Giữ nguyên hoàn toàn hành vi vũ khí Cận chiến.

---

## [v6.14] — 2026-12-18
### Tách góc & Dash né Bom Vòng Đỏ của Côn Bằng Tàn Hồn (`mech_id = 2`)
- **Giải mã & tự động né `mech_id = 2` (`Thuấn Di Ấn · Bom vòng đỏ`) (`src/boss_patterns.py`, `src/modules/auto_helper.py`):**
  - Khi nhận `RECV 0x5a boss_na.mech.2`, bật `_con_bang_bomb_until` suốt **`7.5s`** (phủ trọn 4 nhịp nổ `r1=120px, dur=0.85s` từ `t+2.2s` đến `t+7.0s`).
  - Mỗi acc tự động chạy tách sang **1 góc riêng cách nhau 90° quanh Boss** (`G1S1: 0°`, `G1S2: 90°`, `G1S3: 180°`, `G1S4: 270°`, bán kính `>= 290px`) để tuyệt đối không bao giờ nổ bom đè nhau gây 1-shot.
  - Ngay khi vòng nổ `120px` xuất hiện dưới chân từng acc, Ưu tiên 1B lập tức kích **Shift Dash** thoát khỏi tầm nổ `172px`, hết `7.5s` tự quay lại đánh Boss bình thường.

---

## [v6.13] — 2026-12-18
### Khóa tuyệt đối cự ly Đánh xa ở biên tối đa — chỉ chạy vòng quanh Boss, không bao giờ áp sát
- **Dứt điểm lỗi Shift Dash lao vào mặt Boss ở `src/modules/auto_helper.py`** (bắt quả tang ở capture `CS11` `02:00:49`: `368px → 176px` trong `0.29s`):
  - Với vũ khí Đánh xa (`mode == "ranged"`), nâng ngưỡng Dash tiếp cận từ `380px` lên **`w_ideal_r + 225px`** (vd Trượng/Cung chỉ Dash tiếp cận khi xa `>= 435px`) để điểm đáp luôn cách Boss `>= w_ideal_r + 30px`.
  - **Tắt `normal_orbit_dash`** cho riêng vũ khí Đánh xa (chỉ giữ Dash lùi khẩn cấp khi Boss áp sát `< w_min_r - 12px` và Dash né AoE 1B).
- **Chạy vòng tròn thuần túy ở biên xa nhất cho vũ khí Đánh xa (`src/boss_patterns.py`, `src/modules/auto_helper.py`):**
  - Đẩy vành đai Đánh xa ra đúng biên xa nhất vừa đủ tung chiêu (`Quạt 178–212px`, `Cung/Trượng 198–232px`, `Quyền 224–260px`, `Phiên/Châm 262–300px`, `Bút 335–385px`) — **giữ nguyên hoàn toàn vũ khí cận chiến**.
  - Khi ở trong tầm (`w_min_r..w_max_r`): chạy tiếp tuyến vòng quanh Boss kèm bù nhẹ `-0.18` ra ngoài để chống cắt dây cung vào trong; khi `< w_min_r` lùi thẳng 100%; khi né AoE 1B tăng phạt `+4500` nếu điểm né `< w_min_r - 25px`.

---

## [v6.12] — 2026-12-18
### Sửa lỗi Quy Khư Triều Tịch không dừng sau 4/4 & bật/tắt Menu + Khung Chat
- **Lưu trạng thái `Quy Khư Triều Tịch` riêng theo `(slot_key, map_id)` (`src/main.py`, `src/modules/auto_helper.py`):**
  - Trước đây lưu chung theo `map_id` nên khi 1 acc đào xong 4/4 (`d=0`, vd `Megumi` lúc `02:24:42`), gói `0x7b` từ acc đồng đội chưa đào xong (`CS11`/`MintTea` còn `d > 0`) lập tức ghi đè khiến acc đã xong tiếp tục chạy đi đào và spam `Enter`. Đã tách riêng theo `(slot_key, map_id)` → acc nào đủ 4/4 (`d=0`) dừng ngay lập tức.
- **Chặn `tap_escape_bg()` bấm `Escape` bừa làm mở Menu game (`src/ws_hook.py`):**
  - `window.__tutienTapEscape` giờ **chỉ blur và gửi `Escape` khi thực sự đang focus ô nhập `INPUT`/`TEXTAREA` (khung chat)** — tuyệt đối không gửi `Escape` khi không có khung chat nào mở để tránh bật/tắt Menu hệ thống liên tục.

---

## [v6.11] — 2026-12-18
### Tự đi vào Khe Nứt "Khích" (Linh Vực) theo Đội trưởng
- **Bắt lệnh vào Khe Nứt `SEND 0x12 <eid>` của Đội trưởng (`src/packet_decoder.py`, `src/main.py`, `src/modules/auto_helper.py`):**
  - Thêm `rift_enter` trong `packet_decoder.py` và `handle_leader_rift_enter` trong `auto_helper.py`.
  - Khi bật `🏃 Theo ĐT` và Đội trưởng bước vào Khe Nứt "Khích" / Linh Vực (`SEND 0x12`), thành viên ở cùng Map & cùng Khu:
    - Nếu đứng gần cổng (`<= 240px`): tự nhại gói `SEND 0x12` sau `260–560ms` để bước thẳng vào Khe Nứt theo Đội trưởng.
    - Nếu đứng xa cổng (`> 240px`): lưu tọa độ cổng + gói `0x12` trong `18s`, tự chạy (+ Shift Dash nếu `> 360px`) tới sát cổng `<= 220px` rồi tự gửi `0x12` chui vào.
  - Chặn gửi lệnh tele `0x11` vô ích vào các map phụ bản/Linh Vực (`map_id >= 200`).

---

## [v6.10] — 2026-12-18
### Dỡ bỏ hoàn toàn bộ lọc chặn gói tin & Tách đứt WS Inspector khỏi Main Tool
- **Dỡ bỏ 100% lọc/chặn/bóp nhịp gói tin trong `src/ws_hook.py`:**
  - Xóa hoàn toàn `KEEP_SEND`, `KEEP_RECV`, `hasWantedTag0x49`, `hasUsefulSubIn0xDE` và `window.__tutienFullCapture` / `window.__tutienSetFullCapture`; thống nhất `MAX_BYTES = 524288` (512 KB) cho mọi tab mọi lúc.
  - Mọi gói `SEND` & `RECV` (bao gồm `0xA3`, `0x4C`, `0x4A`, `0x49`, `0x46`, `0x5F`, `0x61`, `0x7F`, `0x4B`...) đều đi qua nguyên vẹn qua cơ chế gom lô IPC `50ms` + đẩy khẩn cấp `0ms` (`scanUrgentIn0xDE` cho `0x4e/0x59/0x5a/0x51/0x44/0x66/0x97/0x61`).
  - Thay `catch (e) {}` nuốt lỗi im lặng bằng `__reportJsErr` đẩy về `diag_log("JS_ERR", ...)` (tối đa 1 lần/5s) qua [game_slot_widget.py](file:///c:/Users/Tu%20Mai/Downloads/Project%20Tu%20tien/src/game_slot_widget.py).
- **Tách đứt hoàn toàn `WS Inspector` khỏi luồng WS lõi (`src/modules/ws_inspector.py`, `src/game_slot_widget.py`):**
  - Gỡ bỏ `_set_all_full_capture` và `set_full_ws_capture` — WS Inspector trở thành bộ nghe thụ động 100%, không còn khả năng thay đổi hành vi của Main Tool khi bật/tắt ghi.
- **Bổ sung `0x4C` & `0x5F` vào danh sách gói đơn của `src/packet_decoder.py`:** Đảm bảo không bỏ sót nếu `0x4C` (giao chiến Boss) hoặc `0x5F` (nhận diện vũ khí) đi lẻ ngoài lô `0xDE`.

---

## [v6.9] — 2026-12-18
### Sửa lỗi chí mạng `ws_hook.py` (nguyên nhân tắt ghi WS là hỏng Nhặt Đồ & Đánh Xa!)
- **Xóa lỗi `ReferenceError: __flushBossDmg is not defined` trong `src/ws_hook.py`:**
  - Khi tắt ghi WS Inspector (`__tutienFullCapture === false`), mỗi lần lô `0xDE` chứa `0x5a` (`boss_killed` / Tuyệt Sát Boss), `hasUsefulSubIn0xDE` gọi hàm `__flushBossDmg(0)` không tồn tại → bị `catch` nuốt và **vứt sạch cả lô `0xDE` chứa `boss_killed` + đồ Boss `0x4e` + vùng né `0x59`**! Đã xóa bỏ và đẩy `0x5a` + `0x4e` khẩn cấp `0ms`.
- **Mở lại 3 gói thiết yếu khi tắt ghi trong `src/ws_hook.py` (giữ CPU nhẹ):**
  - `0x5f` (nhận diện vũ khí, throttle `1.2s`) → nhận diện chuẩn vũ khí Đánh xa/Đánh gần ngay cả khi tắt ghi.
  - `0x49` cho Boss thật (`eid >= 900000`) → không còn lọc mất Boss Bản Đồ / Thượng Giới / Uyên.
  - `0x46` (`slen > 34`, throttle `110ms` ~9Hz ở mọi map) → luôn có tọa độ Boss realtime, phát hiện Boss `hp=0` và giữ cự ly Đánh xa mượt mà kể cả khi tắt ghi.
- **Siết chặt vành đai vũ khí Đánh xa (`src/boss_patterns.py`, `src/modules/auto_helper.py`):**
  - Đẩy tâm Đánh xa lên `98%` tầm bắn (`Cung/Trượng 210px → giữ 186–228px, tâm 206px`), cấm `radial_pull` kéo tiến vào gần Boss khi `dist <= ideal_r`, và lùi thẳng 100% (`-ux_r * 1.0`) khi Boss tiến gần `< min_r`.

---

## [v6.8] — 2026-12-18
### Nâng cấp Né Boss & Tự Động Hóa Sự Kiện Quy Khư Triều Tịch
- **Tự né pha bay lên & bóng đáp xuống của Côn Bằng Tàn Hồn (`mech_id = 3`) (`src/boss_patterns.py`, `src/modules/auto_helper.py`):**
  - Cập nhật `mech_id = 3` thành `"Côn Bằng Giáng Thế"` (`flee_air_shadow`). Khi nhận `0x5a boss_na.mech.3`, bật `_con_bang_air_until` tối đa `9.5s` (tự tắt sớm khi thấy HP Côn Bằng tụt lại sau khi hạ cánh): nhân vật **tự động chạy tránh xa tâm bóng Boss ra ngoài `>= 330px`** (kích Shift Dash nếu `< 220px`) thay vì đứng áp sát bóng chờ ăn đòn đáp `r1=150px`.
  - Nới đệm né vòng đáp lớn `r1 >= 145px` lên `+68px` (`218px`).
- **Chống bước ngược vào Sóng Nhẫn Lan (`st=2`) của Thần Tâm Ma Tạng (`src/modules/auto_helper.py`):**
  - Khi đang có chuỗi Sóng Nhẫn Lan `st=2` (`80–140 / 140–200 / 200–260`) trên sân và nhân vật đã đứng an toàn ngoài `max_ring_r1 + 18px` → **đứng yên chờ cả 3 vòng nổ xong** thay vì lao ngược xuyên qua Nhẫn 2/3 để áp sát Boss (nguyên nhân chính của cả 3 lần tử vong ở `00:04:48`, `00:05:02`, `00:05:17`).
- **Module tự động hóa sự kiện `Quy Khư Triều Tịch` (gắn vào `☁ Sự kiện`) (`src/packet_decoder.py`, `src/main.py`, `src/modules/auto_helper.py`):**
  - Giải mã `RECV 0x7b` (`etype = 0x11`) trên map Quy Khư Hải Nhãn (`map_id = 44`), đọc chính xác bitmask 12 điểm Khư Bảo (`d=0..4095` trên lưới 4×3 quanh `tx, ty`) và cờ cảnh báo triều lên (`r=1`).
  - **Pha 1 (`Triều rút: đào Khư Bảo`):** Tự chạy tới từng điểm Khư Bảo gần nhất theo bitmask `d`, áp sát `<= 65px`, bấm `Enter` đào (+ `Escape` sau `220ms` chống mở khung chat) cho đến khi đủ `4/4` (`d == 0`).
  - **Pha 2 (`Triều sắp lên: rời bãi!`):** Tự chạy + Shift Dash thoát ra ngoài bán kính bãi (`radius + 160px`) tránh sóng quét.
  - **Pha 3 (`Triều lên: Hải Thú tràn bờ`):** Tự quay lại bãi (`<= 380px`) đánh Hải Thú / `Quy Khư Triều Thú Vương`.
  - **Gỡ xung đột với Uyên Khích:** Đặt Quy Khư Triều Tịch (khi `d > 0` đào Khư Bảo hoặc `leave` rời bãi) ưu tiên **cao hơn Uyên Khích Pha 1**, tránh việc Uyên Khích kéo nhân vật rời khỏi bãi lúc đang đào Trân Châu (đã bắt gặp lúc `00:14:40` trong `diag_20261218.log`).

---

## [v6.7] — 2026-12-17
### Nâng cấp Nhặt Đồ Toàn Bộ & Sửa lỗi Mở Khung Chat Uyên Khích
- **Gỡ bỏ hoàn toàn phân loại chủ sở hữu (`owner_pid` / `unlock_ts`) (`src/modules/auto_helper.py`):** Theo bản cập nhật mới của game (đồ người khác không còn hiện ngoài map Boss), bỏ sạch bộ lọc `owner_pid` & `unlock_ts` ở `handle_loot_drops_spawn`, `_try_pickup_nearby_drops`, Ưu tiên 2 và chế độ `🏃 Theo ĐT` — cứ có vật phẩm trên đất là chạy tới và spam `0x0c` nhặt 100% mọi thứ (ưu tiên bước tới đồ vô chủ `owner=0` trước).
- **Chặn kẹt spam khi bị luật chống multi-acc cùng máy (`src/packet_decoder.py`, `src/main.py`, `src/modules/auto_helper.py`):** Bắt `RECV 0x51` `"Máy này đã nhận quà con boss này qua nhân vật khác: không nhặt được đồ của nó"` (`boss_loot_same_device`) → tự động xóa & blacklist 35s đồ Boss (`owner_pid=0`) quanh acc đó để không đứng spam `0x0c` vô ích.
- **Ép tắt `in_boss_zone` khi vừa hạ Boss (`src/modules/auto_helper.py`):** Trong 12s `in_boss_kill_walk` nếu không còn Boss thật sống trong `_realtime_bosses` → ép `in_boss_zone = False` và xóa `_recent_boss_pos` + `_boss_auto_engaged` ngay khi Boss nổ đồ, chấm dứt cảnh nhân vật lượn vòng bỏ qua đồ Boss.
- **Sửa lỗi mở khung chat sau khi mở Rương Uyên Khích (`src/ws_hook.py`, `src/game_slot_widget.py`, `src/modules/auto_helper.py`):** Thêm `window.__tutienTapEscape` / `tap_escape_bg()` (blur ô nhập + gửi phím `Escape`), tự động gọi sau `220ms` khi Pha 3 Uyên Khích bấm `Enter` mở Rương và sau `120ms` khi nhận `Rương Uyên Khích: ...` để đóng ngay khung chat nếu `Enter` vô tình kích hoạt chat.

---

## [v6.6] — 2026-12-17
### Sửa lỗi Tự Nhặt Đồ khi bật Đánh Boss (`src/modules/auto_helper.py`)
- **Dứt điểm lỗi ping-pong bỏ chạy khỏi bãi đồ (`LOOT_WALK_STOP = 95px`):** Khi đã áp sát đồ `<= 95px` (hoặc đang đứng cạnh đồ Boss chờ hết 5s bảo hộ trong 12s sau khi hạ Boss), dừng chân đứng yên tại bãi đồ (`has_close_drop` + `release_all_move_keys()` + `continue`) thay vì rơi xuống Ưu tiên 3 (`want_dodge`) / Ưu tiên 4 (`want_farm`) kéo chạy văng ra xa (đã bắt quả tang ở log `CS11` `18:08:37–18:08:41`: `43px → 227px → 33px → 206px`).
- **Xóa Boss đã chết triệt để & lan truyền `boss_killed` sang cả đội:** `handle_boss_killed` xóa ngay `_realtime_bosses[slot_key]`, ghi `_recent_dead_boss_names` 12s để `_get_live_boss_targets` bỏ qua bản tin `0x58` cũ chưa kịp cập nhật `hp=0` (chấm dứt cảnh class Đánh xa vẫn tưởng Boss sống rồi lùi/Dash ra khỏi bãi đồ Boss!), đồng thời lan truyền `boss_killed` + 12s spam nhặt sang toàn bộ đồng đội cùng Map + cùng Khu trong 1500px.
- **Nới tầm chạy nhặt khi bật Đánh Boss & bảo vệ tránh AoE:** Tăng `loot_max_r` khi `in_boss_zone` từ `240px` → **`380px`** (chỉ bước tới món đồ an toàn ngoài AoE qua `_point_boss_aoe_penalty` + `_steer_avoid_boss_aoe`), hạ ngưỡng kích hoạt bảo hiểm kép `in_boss_kill_walk` xuống `>= 3` món có đồ vô chủ `owner_pid == 0` (hoặc `>= 5` món).
- **Sửa race-condition `handle_loot_other_owner` tự blacklist đồ của mình 35s:** Chặn triệt để đồ khóa dài (`> 6.5s`) của người khác ngay từ `handle_loot_drops_spawn` (kể cả trong `in_boss_burst`) và cấm `handle_loot_other_owner` xóa/blacklist drop có `owner_pid == my_pid` hoặc `owner_pid == 0`.
- **Nâng cấp nhặt đồ cho acc bật `🏃 Theo ĐT`:** Cho phép Follower chạy gom đồ Boss trong 12s sau khi hạ Boss (tầm `720px`), giữ đồ bảo hộ 5s chờ hết khóa thay vì `pop` xóa ngay, và giữ chân `<= 95px` chờ `0x0c` nhặt xong.

---

## [v6.5] — 2026-12-17
### Nâng cấp & Sửa lỗi
- **Xử lý triệt để chiêu bay lên đáp xuống (Côn Bằng · Thuấn Di Ấn `120px` / `150px`) & chống bước vào AoE (`src/modules/auto_helper.py`):**
  - Tăng tần số vòng lặp điều khiển `_follow_timer` từ `120ms` → **`70ms` (~14 Hz)** giúp phản xạ né chiêu `0.85s` nhanh gần gấp đôi và giữ cự ly Đánh xa chắc chắn hơn.
  - Nâng đệm phát hiện vòng đáp lớn (`r1 >= 110px`) lên **`+52px`** (`+58px` trong bộ nắn hướng) và kích Shift Dash thoát sớm từ `rem <= 1.05s`.
  - Nâng cấp `_steer_avoid_boss_aoe` nhìn trước **3 bước (`45px`, `95px`, `155px`)**: nếu mọi hướng bước tới đều dính AoE (`≥ 9500`) trong khi chỗ đang đứng an toàn → **dừng đứng yên tại chỗ an toàn** thay vì cố chọn 1 hướng bước thẳng vào AoE.
  - Cấm `normal_orbit_dash` (Dash lượn vòng) khi trên sân đang có bất kỳ AoE nào trong `_boss_heavy_aoe` (chỉ cho Dash để né AoE 1B hoặc Dash lùi khẩn cấp khi Boss dí sát class Đánh xa).

---

## [v6.4] — 2026-12-17
### Nâng cấp & Sửa lỗi
- **Chống mất dấu Boss khi bị đẩy ra ngoài tầm nhìn ~1050px (`src/modules/auto_helper.py`):**
  - Trong `handle_entity_despawns`: khi `0x4a` despawn 1 Boss đang còn sống (`hp > 0`, chưa có `boss_killed`), lưu tọa độ cuối cùng của Boss vào `_recent_boss_pos` suốt **25 giây** để nhân vật tự chạy quay lại áp sát sau khi né chiêu xa (sửa lỗi Megumi bị văng ra `1.170px` rồi mất dấu Huyền Tinh Chu Mẫu).
- **Lọc rác float `r2` trong gói `0x59` (`src/packet_decoder.py`):** Bổ sung điều kiện `0.0 <= r2 <= 3000.0` trong `_parse_boss_zones_0x59` (chặn giá trị rác `6.4e18` ở biến thể gói của Chu Mẫu).
- **Khóa nhận diện vũ khí chính bằng đòn đánh thường (`src/packet_decoder.py`, `src/main.py`, `src/modules/auto_helper.py`):**
  - `_detect_weapon_kind_0x5f` trả thêm cờ `from_normal`; khi đã khóa vũ khí chính bằng đòn đánh thường (`101/201/301/...`), tuyệt đối không cho skill phụ tu lật ngược sang vũ khí khác (sửa dứt điểm lỗi CS11/MintTea nhảy nhầm sang Kiếm 46px).
- **Nâng cấp triệt để chế độ Tự đi theo Đội trưởng (`follow`) (`src/modules/auto_helper.py`, `src/main.py`):**
  - Thêm **Dấu chân Đội trưởng (Breadcrumb Trail)** lưu mỗi `110px` trên cùng map → Follower đi vòng đúng lối Đội trưởng thay vì chạy đường chim bay đâm thẳng vào tường.
  - Gỡ kẹt 2 pha nhanh hơn (`0.60s` gửi click chuột pathfinding vượt vật cản, `1.25s` bật lách vuông góc `0.65s` thay vì đợi `1.8s`).
  - Bổ sung **Shift Dash đuổi theo Đội trưởng** khi bị tụt xa `> 420px` (CD `1.6s`) và thu hẹp tầm rẽ đi nhặt đồ khi đang theo ĐT xuống `≤ 340px` để không bị bỏ rơi.
  - Khóa gửi đè `0x11` trong `4.5s` sau khi cả đội bấm `🏠 Về làng (0x1e)` (`notify_team_home_sent`).

---

## [v6.3] — 2026-12-17
### Nâng cấp & Sửa lỗi
- **Né Tuyệt Sát Tử Tiêu Tinh Long / Thanh Tiêu Tinh Long (`src/modules/auto_helper.py`):**
  - Sửa lỗi `in_danger_zone` dùng `max(r1 + 140, 1400)` khiến nhân vật đứng ngoài vùng an toàn bị kéo chui ngược vào *Tử Hà Bàn Long* (`r1=60`) và *Tử Tiêu Long Ngâm* (`r1=640`). Đổi sang kiểm tra đúng bán kính thật (`r1 <= 100` dùng `<= 520px`, vòng lớn dùng `<= r1 + 50px`).
  - Thêm khóa **`active_ult_hold`**: khi đang có Tuyệt Sát trên sân (`_boss_safe_zones` hoặc `_is_lethal_ult`), khóa cứng Ưu tiên 3 (không đuổi theo Boss xuyên đường bổ nhào *Hư Không Phá Thiên* / *Long Hồn Phá Thiên*).
  - Mở rộng vùng né đường bóng rồng Tuyệt Sát (`half_w +80px`, `pad_len 120px`, Dash sớm từ `rem <= 2.4s`).
- **Tự nhặt đồ khi hạ Boss (`src/packet_decoder.py`, `src/modules/auto_helper.py`):**
  - Bắt thêm chuỗi `0x51` `"Quà hạ <Tên Boss>:"` làm kênh dự phòng kích hoạt `boss_killed` khi server không gửi `0x5a`.
  - Bảo hiểm kép trong `handle_loot_drops_spawn`: hễ 1 gói `0x4e` rơi đồng loạt `≥ 5` món trong tầm `1200px` → tự bật ngay 12s gom đồ Boss (`950px`) và xóa sạch `_boss_heavy_aoe` / `_boss_safe_zones`.
- **Tự động nhận diện vũ khí & cự ly Đánh gần / Đánh xa (`src/boss_patterns.py`, `src/packet_decoder.py`, `src/modules/auto_helper.py`, `src/main.py`):**
  - Trích xuất bảng tầm đánh thường chuẩn 10 dòng binh khí từ `combat.json` chính thức của wiki (`Kiếm 46px`, `Liêm 60px`, `Đao 84px`, `Tay không 108px`, `Quạt 190px`, `Trượng/Cung 210px`, `Quyền 240px`, `Hồn Phiên/Châm 280px`, `Bút 380px`).
  - Tự đọc `weapon_kind` từ gói `RECV 0x5f` (ưu tiên tuyệt đối đòn đánh thường `NORMAL_ATTACK_TO_WEAPON` và yêu cầu `≥ 2` skill cùng dòng để chống nhảy nhầm do công pháp phụ tu).
  - Nới vành đai Đánh xa (`Cung/Trượng: 174–230px`), bổ sung lùi thẳng 97% tốc độ + Dash lùi khẩn cấp (`< min_r - 20px`) và phạt nặng điểm né 1B lao vào sát Boss cho class đánh xa.
- **Sửa lỗi Hư Không Thôn Thiên Ma & Nhặt đồ sau Boss (`src/modules/auto_helper.py`):**
  - Xóa `_boss_heavy_aoe` trong `handle_boss_killed()` và nhánh `0x46 hp <= 0` để dư chấn Boss đã chết không đẩy nhân vật chạy xa đống đồ.
  - Mở rộng tầm chạy tới đống đồ Boss trong 12s sau khi hạ lên `950px`.
  - Chặn dồn trễ hàng đợi `0x0c` (`base_sched - now <= 95ms`) và ưu tiên món gần nhất trước.
  - Thêm `_steer_avoid_boss_aoe()` bọc ngay trong Ưu tiên 3 (lượn/áp sát Boss) để không dẫm ngược vào vòng nhỏ `44px`/tia `440px`, chạy vòng mượt 1 chiều khi có AoE, thêm bước thoát dài `(265px, 355px)` cho vòng rộng `360px`, và giữ nguyên `_run_away_window` theo `zid` khi `0x59` đếm ngược `< 3.0s`.
### Gỡ bỏ
- **Xóa chức năng `🏃 Kiting Boss` (`kiting_boss`)** khỏi UI từng acc, config và vòng lặp `auto_helper.py` — thay thế hoàn toàn bằng cơ chế tự động Đánh gần / Đánh xa theo vũ khí đang cầm tích hợp sẵn trong `⚔ Đánh Boss`.

---

## [v6.2] — 2026-12-16
### Tính năng mới & Sửa lỗi
- **Thanh màn hình thu nhỏ bên tay phải (`🪟 Mini`)** (`src/game_slot_widget.py`, `src/group_grid_widget.py`, `src/main.py`):
  - Ở chế độ `1×1`, cửa sổ chính chiếm bên trái và các cửa sổ còn lại trong nhóm xếp dọc thành cột live mini (`215–255px`) bên phải; bấm `⛶` trên ô mini để hoán đổi tức thì vào màn hình chính.
  - Nút bật/tắt `🪟 Mini` lưu cấu hình (`mini_strip`), tự ẩn đồng hồ thảo dược/luyện đan khi ô ở trạng thái mini.
- **Sửa lỗi Câu cá Mini-game Ngư Ảnh & đứng yên sau fail (`src/modules/fishing_helper.py`, `src/packet_decoder.py`):**
  - Nâng cấp `analyze_ngu_anh_roi`: lấy dải mặt nước xanh liên tục chính giữa hộp, tách cụm bóng cá (`connected-component`) và bắt buộc `≥ 2/4` hướng xung quanh là nước xanh (loại nhiễu viền tối đáy khung).
  - Bỏ nhánh bấm mù `0.75s`, yêu cầu bóng ổn định 2 nhịp liên tiếp và delay tối thiểu `0.42s`.
  - Xử lý `challenge_done ok=False`, mở rộng regex báo trượt mini-game, thêm cơ chế phát hiện hộp mini-game đóng (`> 1.8s` không có thanh kéo) để tự về `cooldown` quăng cần lại.
- **Sửa lỗi Câu cá Mini-game Thủy Tiễn (`src/modules/fishing_helper.py`):**
  - Chặn thoát sớm bằng `has_bar` khi `mg_type > 0` và lọc nhiễu nền tuyết trắng (*Tuyết Dạ Ngư Hội*) bằng kiểm tra pixel lân cận hộp modal tối.

---

## [v6.0] — 2026-12-15 ~ 2026-12-16
### Kiến trúc & Tính năng mới
- **Boss Pattern Database (`src/boss_patterns.py`):** Tập trung toàn bộ quy tắc né/tầm đánh/triệu hồi của các Boss (Uyên Hạch Độc Tôn `1064`, Bích Diễm Toan Nghê `1063`, Khích Nhãn Yêu `1062`, 6 Boss Thượng Giới `1040..1046`, Thanh Tiêu Tinh Long `979`, Oán Kiếm Vương `1269`, Tiên Ma Đồng Thể `1099`, Hộ Dược Yêu Vương `1023`), lọc mục tiêu triệu hồi (`{1048, 1049, 1050, 1051, 1141}`), đồng bộ `assets/wiki_world.json` (66 Boss).
- **Né Boss v6.0 & Tách độc lập toàn bộ công tắc (`src/modules/auto_helper.py`):**
  - Hỗ trợ `flag_safe == 1` không có vòng sáng (*Long Hồn Phá Thiên*), lưới né 16 hướng × 2 bước, ưu tiên né AoE sắp nổ (`≤ 0.65s`) trước vòng sáng còn lâu, Dash vòng đáp nhanh (*Côn Bằng · Thuấn Di Ấn* `r1 >= 110, rem <= 0.85s`), phân biệt Nhẫn đơn lõi hẹp vs Sóng Nhẫn Lan (`r1 - r2 >= 100`).
  - Mở rộng gấp đôi tầm phát hiện/bám/quay lại Boss (`2000 / 1300 / 3200 / 1400 / 1900 / 6000px`).
  - Tách độc lập hoàn toàn các nút: `⚔ Đánh Boss`, `☁ Sự kiện`, `👁 Thần Thức`, `💰 Nhặt đồ`, `🌀 Farm quái`, `🐾 Farm pack`, `🔄 Về Boss`.
  - **Tự hồi sinh về làng & quay lại vị trí Boss (`🔄 Về Boss`):** 3 pha gỡ kẹt (click chuột vượt chướng ngại vật), tạm khóa nhặt đồ dọc đường khi đang `walk_back`.
  - **Tự dùng Thần Thức Tảo (`👁 Thần Thức`):** Chỉ chạy ở 6 map Thượng Giới, đồng bộ chuẩn CD 30s với server (`0x62 bd 05 01` & `0x51`).
  - **Bia Truyền Thừa:** Khóa cứng đứng yên trả lời quiz (`3.2–4.5s`) để không bị kéo chạy xa làm mất hoàn thành; chia 9 khu vực định vị trên map.
  - **Hỗ trợ Sự kiện tự động (`☁ Sự kiện`):** Lôi Vân, Nguyên Khí Triều, Uyên Khích, Hư Không Liệt Phùng, Bia Truyền Thừa (ưu tiên Sự kiện > Farm quái).
### Gỡ bỏ
- **Gỡ bỏ hoàn toàn Radar Linh Dược bên ngoài** (`src/modules/herb_radar.py`, đăng ký trong `src/modules/__init__.py` & `src/main.py`) — giữ nguyên đồng hồ cây chín Động Phủ (`lbl_herb_timer`) và Tự Luyện Đan (`🔥 Đan`).
- **Gỡ bỏ vòng tròn đỏ tầm đánh thường Boss (`⭕ Vòng Boss`)** do lệch trục chiếu tọa độ màn hình.

---

## [v5.0 – v5.5] — 2026-12-08 ~ 2026-12-14
### Tính năng & Cải tiến nền tảng
- **Tối đa 4 nhân vật / 1 nhóm (`SLOTS_PER_GROUP = 4`)**, chống dupe vật phẩm kho chung trong Tổng kho (`warehouse_cache.json`).
- **Đồng hồ thảo dược Động Phủ & Tự động Luyện Đan (`🔥 Đan` + đếm giờ đan chín)** gắn ngay trên thanh tiêu đề từng cửa sổ nhân vật.
- **Thông báo thưởng Boss chi tiết & Đếm lượt quà Boss (X/3/ngày, tự reset qua ngày)** đưa vào Tin Nhanh từng nhân vật, kèm thông báo nhặt được Mảnh / vật liệu đột phá.
- **Tự xả toàn bộ kỹ năng sẵn sàng (2 bảng skill `1–6 + F2`)**, tách riêng `🌀 Farm quái` (nối mục tiêu + Dash + tự hồi sinh/tắt khi hết linh thạch) và `🐾 Farm pack` (gom pack ≥ 4 quái).
- **Nhặt đồ tự động:** Bỏ qua đồ bảo hộ 5s của người khác để tránh bị khóa cứng điều khiển, hẹn tự nhặt lại ngay sau khi hết bảo hộ; spam nhặt mặc định 12s sau khi hạ Boss.
- **Câu cá ẩn tab 100% + tự giải 3 Mini-game** (*Linh Hoàn*, *Thủy Tiễn*, *Ngư Ảnh*) dùng tín hiệu `RECV 0x5e` chính xác 100%.
- **Tối ưu RAM & GPU:** Chế độ `Nhẹ GPU & Adaptive FPS`, giới hạn memory cache, dọn nút thừa (`Bật H` tổng, `Gom đội` tổng), sửa lỗi dãy Sticker Tag làm méo khung game.
