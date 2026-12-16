# Đặc tả use case kiểm thử chức năng — Engine cảnh báo sớm chất lượng dữ liệu

| Thuộc tính | Nội dung |
|---|---|
| Loại tài liệu | Đặc tả kiểm thử chức năng |
| Mã tài liệu | Chưa xác định |
| Phiên bản | 0.1 |
| Trạng thái | Dự thảo |
| Ngày | 16/12/2026 |
| Nguồn duy nhất | Báo cáo "Cảnh báo sớm chất lượng dữ liệu" (sau đây gọi là **Báo cáo**). Trạng thái phê duyệt của Báo cáo: Chưa xác định. |
| Đơn vị xây dựng / phê duyệt | Chưa xác định |

## 1. MỤC ĐÍCH, PHẠM VI VÀ CÁCH SỬ DỤNG

Tài liệu này xác định các use case kiểm thử chức năng của engine cảnh báo sớm. Mỗi use case có:
- luồng thực hiện;
- trạng thái thay đổi qua từng bước;
- đầu ra yêu cầu.

Tài liệu **không phụ thuộc mã nguồn**. Use case không nhắc tới API, bảng CSDL, tên hàm hay màn hình cụ thể. Mỗi chức năng được mô tả qua đầu vào, trạng thái và kết quả quan sát được. Đơn vị phát triển dùng Phụ lục A để ánh xạ (mapping) từng use case vào thành phần mã khi triển khai kiểm thử.

### 1.1. Người đọc

| Người đọc | Mục đích sử dụng |
|---|---|
| Người thiết kế kiểm thử | Lập bộ dữ liệu và kịch bản kiểm thử theo từng use case |
| Đơn vị phát triển | Ánh xạ use case vào mã; xác định chức năng còn thiếu |
| Người quản lý dữ liệu (steward), chủ sở hữu bảng | Xác nhận đầu ra nghiệp vụ và trả lời các điểm Q-xx |

### 1.2. Phạm vi

| Phân loại | Nội dung |
|---|---|
| Trong phạm vi | Các chức năng mô tả tại mục 5–10 của Báo cáo: xếp Tier, sinh monitor, điều phối, thu metric, lưu trữ chỉ số, phát hiện, xử lý cảnh báo và sự cố, thông báo, phản hồi, học máy, tích hợp catalog, giao diện theo dõi |
| Ngoài phạm vi | Ba nhóm sai sót mà Báo cáo xác định engine không bắt được (mục 9, phần "Những gì engine không bắt được"):<br>- dữ liệu sai nhưng hợp lệ và có hình dạng bình thường;<br>- dữ liệu sai ổn định từ trước khi bật monitor;<br>- định nghĩa chỉ tiêu thay đổi mà không có thông báo |
| Ngoài phạm vi | Kiểm thử hiệu năng và tải. Ngoại lệ: các ràng buộc về tài nguyên đã nêu trong Báo cáo (UC-17) |
| Phụ thuộc | Các tham số Báo cáo ghi "chưa xác định", "chờ xác nhận" hoặc "đề xuất". Toàn bộ được tập trung tại mục 5 (Q-39 đến Q-61). Giá trị tự đặt dùng để kiểm thử nhóm Q-43, Q-44, Q-55, Q-58 tập trung tại mục 5.1 |

### 1.3. Quy ước

- **UC-xx**: mã use case. **UC-xx.Oy**: mã đầu ra yêu cầu thứ y của UC-xx. Một use case chỉ đạt khi mọi đầu ra yêu cầu của nó đều đạt.
- **SM-xx.Tz**: mã chuyển trạng thái trong mô hình trạng thái SM-xx tại mục 3.
- Ký hiệu `[SM-xx: A → B]` trong luồng nghĩa là bước đó làm đối tượng chuyển từ trạng thái A sang trạng thái B.
- Tham số có giá trị trong Báo cáo được ghi đúng giá trị đó. Tham số chưa có giá trị được ghi "Phụ thuộc Q-xx".
- Tham số, công thức và số liệu ví dụ lấy từ Báo cáo. Các giá trị biên dùng để dựng dữ liệu kiểm thử (tổng điểm Tier, số điểm, số cột, số yêu cầu, số kỳ…) và các bộ điểm cụ thể do biên tập chọn; danh sách tại mục 6 (RN-03, RN-04, RN-08, RN-09).
- Q-39 đến Q-61 dẫn chiếu tới câu hỏi Q hoặc quyết định DEC đã có trong repo (cột "Q/DEC liên quan" ở mục 5). Khi trả lời, câu trả lời được ghi tại một nơi và các mã liên quan dẫn chiếu về nơi đó.

## 2. THUẬT NGỮ

| Thuật ngữ | Định nghĩa (theo Báo cáo) |
|---|---|
| Metric (chỉ số) | Con số đo được trên một bảng, cột hoặc pipeline tại một kỳ |
| Monitor | Cấu hình xác định: đo metric nào, trên tài sản nào, so với cái gì, báo cho ai |
| Kỳ dữ liệu | Ngày mà dữ liệu thuộc về |
| Thu lúc | Thời điểm thực hiện phép đo |
| Lần đo chốt | Lần đo cuối cùng của một kỳ; chỉ lần đo này được đưa vào lịch sử học |
| Cửa sổ ổn định (settle window) | Khoảng thời gian một kỳ còn có thể nhận dữ liệu muộn. Trong khoảng này, kỳ được gọi là **kỳ chưa đóng** |
| Cờ loại trừ | Dấu hiệu cho biết điểm đo không được dùng để học. Áp dụng cho: ngày lễ, Tết theo lịch nghiệp vụ; điểm đã xác nhận là sự cố; kỳ nạp bù |
| Đặt lại baseline | Mốc mà các điểm trước đó không còn được dùng để học |
| SHADOW | Chế độ chạy thử: monitor đánh giá nhưng không gửi cảnh báo thật |
| Sự cố gốc / sự cố con | Sự cố con là sự cố ở bảng phía sau, phát sinh khi bảng phía trước đang có sự cố mở. Sự cố con không gửi thông báo riêng |
| Tier | Mức quan trọng của bảng, từ 1 đến 4 |
| P1–P4 | Mức ưu tiên của sự cố |

## 3. MÔ HÌNH TRẠNG THÁI ĐỘC LẬP

Phần này định nghĩa các đối tượng có trạng thái và các chuyển trạng thái hợp lệ của chúng. Use case ở mục 4 dẫn chiếu tới các mã chuyển trạng thái này. Một lần kiểm thử chuyển trạng thái đạt khi thỏa đồng thời hai điều kiện:
- trạng thái sau đúng như mô tả;
- không có chuyển trạng thái nào ngoài danh sách được phép xảy ra.

### 3.1. SM-01. Vòng đời monitor

```mermaid
stateDiagram-v2
    [*] --> NapBu: Tạo monitor (metric thuộc K-06)
    [*] --> SHADOW: Tạo monitor (metric khác)
    NapBu --> SHADOW: Nạp bù lịch sử xong
    SHADOW --> HoatDong: Đủ điểm học
    HoatDong --> SHADOW: Sai số dự báo cao kéo dài
    HoatDong --> SHADOW: Phát hiện thay đổi schema (học lại từ đầu)
    SHADOW --> SHADOW: Phát hiện thay đổi schema (học lại từ đầu)
    SHADOW --> DaXoa: Xóa monitor
    HoatDong --> DaXoa: Xóa monitor
```

| Mã | Trạng thái trước | Sự kiện / điều kiện | Trạng thái sau | Nguồn |
|---|---|---|---|---|
| SM-01.T1 | — | Tạo monitor: sinh từ Tier của bảng, hoặc tạo qua thao tác của catalog. Metric thuộc nhóm nạp bù K-06 | Đang nạp bù lịch sử | Mục 5 (K-06), mục 7 (Khối điều phối) |
| SM-01.T2 | — | Tạo monitor; metric không thuộc nhóm K-06 | SHADOW | Mục 5, mục 7 |
| SM-01.T3 | Đang nạp bù lịch sử | Nạp bù xong số kỳ bằng cửa sổ huấn luyện | SHADOW | Mục 5 (K-06) |
| SM-01.T4 | SHADOW | Đủ điểm học. Metric so theo thứ: có ít nhất 5 điểm cùng thứ. Metric khác: Phụ thuộc Q-40 | Hoạt động (gửi cảnh báo) | Mục 8 (Ví dụ 2), Bảng 3 |
| SM-01.T5 | Hoạt động | Sai số dự báo cao kéo dài (ngưỡng: Phụ thuộc Q-39) | SHADOW | Mục 7 (Khối phát hiện, Khối điều phối) |
| SM-01.T6 | Hoạt động hoặc SHADOW | Phát hiện thay đổi schema | SHADOW. Lịch sử trước thời điểm thay đổi không còn được dùng | Mục 10 |
| SM-01.T7 | Bất kỳ | Tier của bảng thay đổi | Bộ monitor được sinh lại; mỗi monitor mới đi theo T1 hoặc T2 | Mục 5 (Xếp Tier) |
| SM-01.T8 | Hoạt động hoặc SHADOW | Thao tác xóa monitor | Đã xóa | Mục 7 (Khối điều phối) |

Ràng buộc:
- Ở trạng thái SHADOW và Đang nạp bù lịch sử, monitor không phát sinh thông báo.
- Việc monitor quy tắc cố định có phải qua SHADOW hay không: Phụ thuộc Q-60.

### 3.2. SM-02. Vòng đời điểm đo và kỳ dữ liệu

| Mã | Trạng thái trước | Sự kiện / điều kiện | Trạng thái sau | Nguồn |
|---|---|---|---|---|
| SM-02.T1 | — | Có lần đo đầu tiên cho kỳ | Kỳ chưa đóng. Kỳ chỉ được đánh giá bằng quy tắc tĩnh | Mục 5 (Chu kỳ thu) |
| SM-02.T2 | Kỳ chưa đóng | Có thêm lần đo trong cùng kỳ | Kỳ chưa đóng. Lần đo mới thay thế lần đo trước làm ứng viên chốt | Mục 5 (Mỗi lần đo…) |
| SM-02.T3 | Kỳ chưa đóng | Hết cửa sổ ổn định (độ dài: Phụ thuộc Q-47) | Đã chốt. Lần đo chốt cuối được đánh giá bất thường và trở thành Điểm học hợp lệ | Mục 5 |
| SM-02.T4 | Điểm học hợp lệ | Kỳ là ngày lễ hoặc Tết theo lịch nghiệp vụ, hoặc là kỳ nạp bù | Điểm loại trừ | Mục 5, Bảng 3 |
| SM-02.T5 | Điểm học hợp lệ | Sự cố chứa điểm này được đóng với nhãn xác nhận là sự cố | Điểm loại trừ | Mục 8 (Từ điểm bất thường đến sự cố) |
| SM-02.T6 | Điểm học hợp lệ hoặc Điểm loại trừ | Có lần đặt lại baseline sau thời điểm của điểm | Ngoài cửa sổ học | Bảng 3 (quy tắc chung) |
| SM-02.T7 | Điểm học hợp lệ | Có hơn 12 điểm cùng thứ mới hơn điểm này | Ngoài cửa sổ học (chỉ đối với metric so theo thứ) | Bảng 3 (quy tắc chung) |

### 3.3. SM-03. Kết quả đánh giá

| Mã | Điều kiện | Kết quả | Nguồn |
|---|---|---|---|
| SM-03.T1 | Giá trị đạt quy tắc, hoặc nằm trong dải dự báo | PASS | Mục 8 |
| SM-03.T2 | Giá trị vi phạm ở mức cảnh báo | WARN | Mục 8 |
| SM-03.T3 | Giá trị vi phạm ở mức lỗi | FAIL | Mục 8 |
| SM-03.T4 | Metric dạng tỷ lệ có mẫu số dưới mức tối thiểu | Không đánh giá; không nới dải, không gửi cảnh báo (Q-56). Mức tối thiểu: Phụ thuộc Q-41 | Bảng 3 |

Ranh giới giữa WARN và FAIL của từng phương pháp do đơn vị vận hành tự xác định (Q-45); giá trị hiện hành là DEC-02 (`k_warn = k_fail − 1`).

### 3.4. SM-04. Vòng đời sự cố

```mermaid
stateDiagram-v2
    [*] --> Moi: Bất thường kéo dài đủ số lần đo
    [*] --> SuCoCon: Bảng phía trước đang có sự cố mở
    Moi --> DaTiepNhan
    DaTiepNhan --> DaGiao
    DaGiao --> DaXuLy: Đóng (nguyên nhân gốc + lý do đóng)
    SuCoCon --> DaXuLy: Phụ thuộc Q-54
```

| Mã | Trạng thái trước | Sự kiện / điều kiện | Trạng thái sau | Nguồn |
|---|---|---|---|---|
| SM-04.T1 | — | Bất thường kéo dài đủ số lần đo đã cấu hình cho monitor (Phụ thuộc Q-46); bảng phía trước không có sự cố mở | Mới (sự cố gốc) | Mục 8 |
| SM-04.T2 | — | Bất thường ở bảng phía sau trong khi bảng phía trước theo lineage đang có sự cố mở | Sự cố con, gắn vào sự cố gốc; không gửi thông báo riêng | Mục 7, mục 8 |
| SM-04.T3 | Mới, Đã tiếp nhận hoặc Đã giao | Bất thường mới cùng nguồn gốc, xuất hiện trong vòng 2 kỳ đo kể từ lần bất thường gần nhất | Giữ nguyên trạng thái. Bất thường được gắn vào sự cố đang mở; không mở sự cố mới | Mục 8 |
| SM-04.T4 | Mới | Người xử lý tiếp nhận | Đã tiếp nhận | Mục 8 |
| SM-04.T5 | Đã tiếp nhận | Giao người xử lý | Đã giao người xử lý | Mục 8 |
| SM-04.T6 | Đã giao người xử lý | Đóng, có nguyên nhân gốc và một lý do đóng thuộc danh sách: đã sửa / báo động giả / thay đổi có chủ đích / không xử lý | Đã xử lý | Mục 8 |
| SM-04.T7 | Mới | Quá thời hạn tiếp nhận của mức ưu tiên, tính từ lúc mở | Giữ trạng thái; sự cố mang cờ "Quá hạn" | Q-44.2 (tự đặt, mục 5.1) |
| SM-04.T8 | Mới, Đã tiếp nhận hoặc Đã giao | Quá thời hạn xử lý xong của mức ưu tiên, tính từ lúc mở | Giữ trạng thái; sự cố mang cờ "Quá hạn" | Q-44.3 (tự đặt, mục 5.1) |
| SM-04.T9 | Mang cờ "Quá hạn" | Cờ tồn tại đủ thời gian chuyển cấp | Sự cố được chuyển cấp; người nhận: Phụ thuộc Q-44.6 | Q-44.6 (tự đặt, mục 5.1) |

Chưa xác định:
- được phép bỏ qua bước hoặc quay lại trạng thái trước không: Phụ thuộc Q-53;
- sự cố con xử lý thế nào khi sự cố gốc đóng: Phụ thuộc Q-54.

### 3.5. SM-05. Nguy cơ trễ của một batch (LW-04)

| Mã | Trạng thái trước | Sự kiện / điều kiện | Trạng thái sau | Nguồn |
|---|---|---|---|---|
| SM-05.T1 | Chưa chạy | Batch bắt đầu | Đang chạy, đúng hạn | Mục 8 (Ví dụ 1) |
| SM-05.T2 | Đang chạy, đúng hạn | ETA dự báo muộn hơn hạn | Có nguy cơ: ghi nhận và theo dõi, chưa mở sự cố | Mục 8 (Ví dụ 1, lúc 01:30) |
| SM-05.T3 | Có nguy cơ | Xu hướng ETA qua nhiều lần đo xác nhận khả năng xong sau hạn (quy tắc cụ thể: Phụ thuộc Q-61) | Đã mở sự cố; báo owner pipeline và bên dùng báo cáo | Mục 8 (Ví dụ 1, lúc 02:30) |
| SM-05.T4 | Đã mở sự cố | Lần đo tiếp theo | Đã mở sự cố; sự cố được cập nhật ETA mới | Mục 8 (Ví dụ 1, lúc 03:30) |
| SM-05.T5 | Đã mở sự cố | Đến hạn mà bảng chưa nạp đủ | Báo cáo phía sau được gắn nhãn "chưa đủ dữ liệu"; báo cáo vẫn chạy (Q-57) | Mục 8 (Ví dụ 1, lúc 05:00) |
| SM-05.T6 | Đã mở sự cố | Batch xong và báo cáo chạy lại | Sự cố đóng (chủ thể đóng: Phụ thuộc Q-59) | Mục 8 (Ví dụ 1, lúc 05:50) |
| SM-05.T7 | Có nguy cơ | ETA trở lại trước hạn | Chưa xác định (Phụ thuộc Q-61) | — |

### 3.6. SM-06. Tier của bảng

| Mã | Trạng thái trước | Sự kiện / điều kiện | Trạng thái sau | Nguồn |
|---|---|---|---|---|
| SM-06.T1 | Chưa xếp | Engine tính điểm theo 5 tiêu chí | Đề xuất Tier (engine tính) | Mục 5 (Xếp Tier) |
| SM-06.T2 | Đề xuất Tier | Chủ sở hữu bảng xác nhận | Tier đã xác nhận; bộ monitor được sinh theo Tier | Mục 5 |
| SM-06.T3 | Tier đã xác nhận | Điểm, tiêu chí hoặc lineage thay đổi làm Tier thay đổi | Đề xuất Tier mới. Sau khi xác nhận thì kích hoạt SM-01.T7 | Mục 5 |
| SM-06.T4 | Tier đã xác nhận | Đủ chu kỳ đánh giá lại kể từ lần xác nhận gần nhất | Đề xuất Tier được tính lại; chờ xác nhận như SM-06.T2 | Q-43.7 (tự đặt, mục 5.1) |

## 4. USE CASE KIỂM THỬ CHỨC NĂNG

Các use case được nhóm theo chức năng. Nhóm chức năng (F-xx) chính là phạm vi để ánh xạ vào mã.

| Mã | Nhóm chức năng | Use case |
|---|---|---|
| F-01 | Quản lý tài sản và Tier | UC-01 – UC-03 |
| F-02 | Sinh và quản lý vòng đời monitor | UC-04 – UC-08 |
| F-03 | Điều phối và kích hoạt | UC-09 – UC-12 |
| F-04 | Thu metric | UC-13 – UC-17 |
| F-05 | Lưu trữ chỉ số và lịch sử học | UC-18 – UC-20 |
| F-06 | Phát hiện bằng quy tắc cố định | UC-21 |
| F-07 | Phát hiện bằng ngưỡng tự học hoặc dự báo | UC-22 – UC-35 |
| F-08 | Xử lý cảnh báo và sự cố | UC-36 – UC-41, UC-55 |
| F-09 | Thông báo và gắn nhãn dữ liệu phía sau | UC-42 – UC-43 |
| F-10 | Phản hồi, lịch nghiệp vụ và khai báo trước | UC-44 – UC-45 |
| F-11 | Học máy | UC-46 – UC-48 |
| F-12 | Tích hợp catalog | UC-49 |
| F-13 | Giao diện theo dõi | UC-50 – UC-51 |
| F-14 | Kịch bản đầu-cuối | UC-52 – UC-54 |

### 4.1. F-01. Quản lý tài sản và Tier

#### UC-01. Tính điểm và xếp Tier
- **Nguồn:** mục 5 (Xếp Tier). **Phụ thuộc:** Q-43.
- **Mục tiêu:** Engine cộng điểm 5 tiêu chí và xếp bảng vào đúng Tier.
- **Tiền điều kiện:** Bảng chưa được xếp Tier (SM-06: Chưa xếp).
- **Dữ liệu kiểm thử:** Bốn bảng có tổng điểm lần lượt là 11, 10, 3 và 2. Mỗi tiêu chí được chấm từ 0 đến 3. Không bảng nào phục vụ cơ quan quản lý, chứa dữ liệu cốt lõi, hay nằm phía trước một bảng Tier 1.
- **Luồng:**
  1. Nạp điểm 5 tiêu chí cho từng bảng.
  2. Yêu cầu engine tính Tier `[SM-06: Chưa xếp → Đề xuất Tier]`.
- **Đầu ra yêu cầu:**
  - UC-01.O1. Tổng 11 → Tier 1. Tổng 10 → Tier 2. Tổng 3 → Tier 3. Tổng 2 → Tier 4. Quy tắc: từ 11 điểm là Tier 1; 7–10 là Tier 2; 3–6 là Tier 3; dưới 3 là Tier 4.
  - UC-01.O2. Tier ở trạng thái "đề xuất" và chưa sinh monitor cho tới khi chủ sở hữu xác nhận.
  - UC-01.O3. Tiêu chí "số bảng phía sau" được chấm theo thang tự đặt (mục 5.1, Q-43.2): bảng có 0, 2, 3 và 6 bảng phía sau theo lineage lần lượt được 0, 1, 2 và 3 điểm.

#### UC-02. Quy tắc bắt buộc khi xếp Tier
- **Nguồn:** mục 5. **Phụ thuộc:** Q-43.
- **Mục tiêu:** Các quy tắc bắt buộc được áp dụng sau khi tính điểm và ghi đè kết quả tính điểm.
- **Dữ liệu kiểm thử:**
  - Bảng A: tổng 4 điểm, phục vụ cơ quan quản lý.
  - Bảng B: tổng 2 điểm, chứa dữ liệu cốt lõi.
  - Bảng C: tổng 4 điểm, nằm phía trước bảng A theo lineage.
- **Luồng:** Engine tính Tier cho A, B, C.
- **Đầu ra yêu cầu:**
  - UC-02.O1. A là Tier 1; B là Tier 1.
  - UC-02.O2. C không thấp hơn Tier 2.
  - UC-02.O3. Lý do áp quy tắc được hiển thị kèm Tier đề xuất.

#### UC-03. Chủ sở hữu xác nhận Tier
- **Nguồn:** mục 5.
- **Mục tiêu:** Tier chỉ có hiệu lực sau khi chủ sở hữu bảng xác nhận.
- **Tiền điều kiện:** Bảng ở trạng thái Đề xuất Tier.
- **Luồng:**
  1. Chủ sở hữu xác nhận Tier `[SM-06: Đề xuất → Đã xác nhận]`.
  2. Engine sinh bộ monitor (chuyển sang UC-04).
- **Đầu ra yêu cầu:**
  - UC-03.O1. Tier đã xác nhận được lưu, kèm người xác nhận và thời điểm xác nhận.
  - UC-03.O2. Trước khi xác nhận, không có monitor nào được sinh cho bảng.
  - UC-03.O3. Ghi đè Tier không kèm lý do bị từ chối; ghi đè có lý do được lưu kèm người ghi đè, thời điểm và lý do (Q-43.5, tự đặt).

### 4.2. F-02. Sinh và quản lý vòng đời monitor

#### UC-04. Sinh bộ monitor theo Tier
- **Nguồn:** mục 5 (bảng Monitor × Tier).
- **Mục tiêu:** Bộ monitor sinh ra khớp với ma trận Monitor × Tier.
- **Dữ liệu kiểm thử:** Bốn bảng, mỗi bảng một Tier từ 1 đến 4. Bảng Tier 2 có hạn cứng và có dữ liệu đối soát.
- **Luồng:** Xác nhận Tier cho cả bốn bảng `[SM-01.T1/T2]`.
- **Đầu ra yêu cầu:**
  - UC-04.O1. Mọi Tier đều có monitor độ kịp thời, cấu trúc bảng, dữ liệu cá nhân chưa gắn nhãn.
  - UC-04.O2. Số hàng toàn bảng: Tier 1–2 có; Tier 3 có, lấy từ thống kê hệ thống; Tier 4 không có.
  - UC-04.O3. Dự báo trễ giữa batch: Tier 1 có; Tier 2 chỉ có khi có hạn cứng; Tier 3–4 không có.
  - UC-04.O4. Số hàng theo phân đoạn: Tier 1 có; Tier 2 chỉ một chiều chính; Tier 3–4 không có.
  - UC-04.O5. Null và trùng trên cột khóa, cột bắt buộc: Tier 1–2 có; Tier 3–4 không có.
  - UC-04.O6. Phân phối và tổng giá trị cột nghiệp vụ: chỉ Tier 1.
  - UC-04.O7. Đối soát với nguồn: Tier 1 có; Tier 2 chỉ khi có dữ liệu đối soát.
  - UC-04.O8. Quy tắc đặc thù Việt Nam: Tier 1–2 có; Tier 3 chạy theo tuần; Tier 4 không có.
  - UC-04.O9. Chu kỳ đánh giá và độ nhạy:

    | Tier | Chu kỳ đánh giá | Độ nhạy |
    |---|---|---|
    | 1 | Mỗi kỳ nạp | Cao nhất |
    | 2 | Mỗi kỳ nạp | Trung bình |
    | 3 | Hằng ngày | Thấp |
    | 4 | Hằng tuần | Chỉ báo cáo |

  - UC-04.O10. Mọi monitor mới ở trạng thái SHADOW hoặc Đang nạp bù lịch sử.

#### UC-05. Sinh lại monitor khi Tier thay đổi
- **Nguồn:** mục 5.
- **Tiền điều kiện:** Bảng Tier 2 có monitor ở trạng thái Hoạt động.
- **Luồng:**
  1. Tier đổi thành 1 và được xác nhận `[SM-06.T3]`.
  2. Engine sinh lại bộ monitor `[SM-01.T7]`.
- **Đầu ra yêu cầu:**
  - UC-05.O1. Bộ monitor khớp ma trận của Tier mới (đối chiếu UC-04).
  - UC-05.O2. Monitor mới sinh ở SHADOW; monitor này không gửi cảnh báo cho tới khi đủ điều kiện SM-01.T4.

#### UC-06. Monitor chuyển từ SHADOW sang Hoạt động
- **Nguồn:** mục 8 (Ví dụ 2), Bảng 3. **Phụ thuộc:** Q-40.
- **Dữ liệu kiểm thử:** Monitor so theo thứ. Có 4 điểm hợp lệ cùng thứ Hai, sau đó thêm điểm thứ 5.
- **Luồng:**
  1. Với 4 điểm, đánh giá một giá trị bất thường.
  2. Thêm điểm thứ 5 `[SM-01: SHADOW → Hoạt động]`.
  3. Đánh giá lại một giá trị bất thường.
- **Đầu ra yêu cầu:**
  - UC-06.O1. Ở bước 1, kết quả đánh giá được lưu nhưng không có thông báo và không mở sự cố.
  - UC-06.O2. Ở bước 3, kết quả được xử lý như cảnh báo thật (đi tiếp sang F-08).
  - UC-06.O3. Điểm loại trừ không được tính vào ngưỡng 5 điểm.

#### UC-07. Tự chuyển về SHADOW khi sai số dự báo cao kéo dài
- **Nguồn:** mục 7. **Phụ thuộc:** Q-39.
- **Luồng:**
  1. Monitor ở trạng thái Hoạt động có sai số dự báo vượt ngưỡng kéo dài.
  2. Khối phát hiện báo về khối điều phối `[SM-01: Hoạt động → SHADOW]`.
- **Đầu ra yêu cầu:**
  - UC-07.O1. Monitor chuyển sang SHADOW và ngừng gửi cảnh báo.
  - UC-07.O2. Có bản ghi lý do chuyển trạng thái.

#### UC-08. Học lại từ đầu khi schema thay đổi
- **Nguồn:** mục 10.
- **Luồng:**
  1. Cột đang được monitor bị đổi kiểu dữ liệu.
  2. Engine phát hiện thay đổi schema (UC-11) `[SM-01.T6]`, `[SM-02.T6]`.
- **Đầu ra yêu cầu:**
  - UC-08.O1. Các điểm trước thay đổi không được dùng để tính dải dự báo.
  - UC-08.O2. Monitor chạy SHADOW cho tới khi đủ điểm học mới.

### 4.3. F-03. Điều phối và kích hoạt

#### UC-09. Kích hoạt khi batch hoặc partition hoàn tất (K-01)
- **Nguồn:** mục 5 (Chu kỳ thu), mục 7.
- **Luồng:** Phát sự kiện batch hoàn tất cho một bảng Tier 1.
- **Đầu ra yêu cầu:**
  - UC-09.O1. Các metric MET-01, MET-04 và MET-10 đến MET-18 được thu, chỉ trên partition hoặc kỳ mới.
  - UC-09.O2. Chu kỳ thu của mỗi metric không thưa hơn chu kỳ nạp của tài sản.

#### UC-10. Kích hoạt theo lịch khi dữ liệu không về
- **Nguồn:** mục 7 (Khối điều phối), Bảng 3 LW-03.
- **Dữ liệu kiểm thử:** Bảng không có batch nào trong ngày; không có sự kiện nào được phát.
- **Luồng:** Đến lịch kiểm tra độ kịp thời.
- **Đầu ra yêu cầu:**
  - UC-10.O1. Monitor độ kịp thời vẫn chạy, không cần sự kiện batch.
  - UC-10.O2. Số giờ từ lần nạp cuối tăng theo thời gian và được đánh giá theo UC-27.

#### UC-11. Phát hiện thay đổi DDL qua sự kiện và qua snapshot bù (K-02, K-03)
- **Nguồn:** mục 5.
- **Luồng:**
  1. Phát sự kiện DDL đổi tên cột.
  2. Ở một lần khác, thay đổi DDL nhưng làm mất sự kiện; sau đó chạy chu kỳ K-03.
- **Đầu ra yêu cầu:**
  - UC-11.O1. Bước 1: snapshot cấu trúc (MET-09) được thu ngay theo sự kiện.
  - UC-11.O2. Bước 2: snapshot định kỳ phát hiện thay đổi mà sự kiện đã bỏ lỡ.

#### UC-12. Yêu cầu tính lại đi qua hàng đợi và được gộp
- **Nguồn:** mục 7 (Khối thu metric).
- **Luồng:** Gửi liên tiếp 3 yêu cầu tính lại cho cùng một bảng trước khi hàng đợi được xử lý.
- **Đầu ra yêu cầu:** UC-12.O1. Bảng chỉ được tính lại một lần.

### 4.4. F-04. Thu metric

#### UC-13. Gộp monitor thành một truy vấn chạy tại nguồn
- **Nguồn:** mục 7 (Khối thu metric), mục 6.
- **Dữ liệu kiểm thử:** Một bảng có nhiều monitor cùng kỳ: số hàng, null của 2 cột, trùng khóa.
- **Luồng:** Kích hoạt thu cho kỳ đó.
- **Đầu ra yêu cầu:**
  - UC-13.O1. Các monitor cùng bảng, cùng kỳ được gộp; số truy vấn gửi tới nguồn ít hơn số monitor.
  - UC-13.O2. Truy vấn chạy tại hệ thống nguồn; chỉ con số tổng hợp được trả về.
  - UC-13.O3. Kho chỉ số không chứa dòng dữ liệu thô nào.
  - UC-13.O4. Metric lấy được từ metadata thì không quét dữ liệu.

#### UC-14. Chờ khi kỳ chưa đủ dữ liệu
- **Nguồn:** mục 7.
- **Luồng:** Kích hoạt thu khi kỳ chưa đủ dữ liệu.
- **Đầu ra yêu cầu:** UC-14.O1. Việc thu được hoãn. Không ghi điểm học cho kỳ đó.

#### UC-15. Nhận metric do job bên ngoài đẩy vào (K-05)
- **Nguồn:** mục 5, mục 7.
- **Dữ liệu kiểm thử:** Job bên ngoài đẩy metric MET-18 (join_ratio), MET-28 (access_volume), MET-31 (feature_profile).
- **Đầu ra yêu cầu:**
  - UC-15.O1. Metric được lưu như metric do engine tự thu (theo UC-18).
  - UC-15.O2. Metric được đánh giá theo monitor tương ứng.

#### UC-16. Nạp bù lịch sử khi tạo monitor (K-06)
- **Nguồn:** mục 5, mục 10.
- **Luồng:** Tạo monitor null rate trên bảng có cột thời gian tạo bản ghi `[SM-01.T1 → T3]`.
- **Đầu ra yêu cầu:**
  - UC-16.O1. Metric MET-01, MET-04 và MET-10 đến MET-13 được tính lại từ cột thời gian, cho số kỳ bằng cửa sổ huấn luyện.
  - UC-16.O2. Việc nạp bù chỉ chạy một lần.
  - UC-16.O3. Sau nạp bù, monitor ở SHADOW.

#### UC-17. Giới hạn tài nguyên khi quét
- **Nguồn:** mục 10. **Phụ thuộc:** Q-55 (giá trị tự đặt tại mục 5.1).
- **Dữ liệu kiểm thử:** Một nguồn có 3 truy vấn đo chờ chạy cho bảng Tier 1, Tier 2 và Tier 4; một truy vấn đo chạy quá 300 giây.
- **Đầu ra yêu cầu:**
  - UC-17.O1. Truy vấn đo chạy trong nhóm tài nguyên (resource pool) riêng, có giới hạn bộ nhớ, thời gian chạy và số truy vấn đồng thời.
  - UC-17.O2. Khi tài nguyên không đủ cho mọi bảng, việc thu được ưu tiên theo Tier.
  - UC-17.O3. Không quá 2 truy vấn đo chạy đồng thời trên một nguồn; truy vấn của bảng Tier 1 chạy trước.
  - UC-17.O4. Truy vấn chạy quá 300 giây bị hủy; kỳ đó của monitor bị bỏ và có bản ghi lỗi thu thập; không sinh kết quả đánh giá cho kỳ đó.
  - UC-17.O5. Khi tài nguyên không đủ, truy vấn của bảng Tier 4 bị bỏ qua và có bản ghi lý do.

### 4.5. F-05. Lưu trữ chỉ số và lịch sử học

#### UC-18. Lưu điểm đo theo khóa; chỉ lần đo chốt được học
- **Nguồn:** mục 5 (Mỗi lần đo được lưu thành một dòng).
- **Dữ liệu kiểm thử:**
  - Kỳ 23/11 được đo hai lần, lúc 02:30 và 05:52.
  - Metric null của cột số định danh tại lần đo 05:52: tử số 2.394.000, mẫu số 126.000.000.
- **Luồng:** Thu hai lần trong kỳ, sau đó chốt kỳ `[SM-02.T1 → T2 → T3]`.
- **Đầu ra yêu cầu:**
  - UC-18.O1. Mỗi điểm được lưu theo khóa (monitor, phân đoạn, kỳ dữ liệu), kèm thời điểm thu.
  - UC-18.O2. Chỉ lần đo 05:52 có mặt trong lịch sử học.
  - UC-18.O3. Tử số và mẫu số được lưu riêng; giá trị tỷ lệ là 1,90%.
  - UC-18.O4. Chuỗi của các metric và phân đoạn khác nhau không bị trộn vào nhau.

#### UC-19. Áp cờ loại trừ và mốc đặt lại baseline
- **Nguồn:** mục 5, Bảng 3.
- **Dữ liệu kiểm thử:** Chuỗi cùng thứ gồm: 1 điểm Tết, 1 kỳ nạp bù, 1 điểm thuộc sự cố đã xác nhận, 2 điểm trước mốc đặt lại baseline, và các điểm hợp lệ.
- **Luồng:** Tính dải cho kỳ mới `[SM-02.T4–T6]`.
- **Đầu ra yêu cầu:** UC-19.O1. Dải được tính chỉ trên các điểm hợp lệ. Năm điểm nêu trên không tham gia tính dải.

#### UC-20. Kỳ chưa đóng chỉ đánh giá bằng quy tắc tĩnh
- **Nguồn:** mục 5. **Phụ thuộc:** Q-47.
- **Luồng:**
  1. Đo kỳ hiện tại khi còn trong cửa sổ ổn định; giá trị vượt dải học và đồng thời vi phạm một quy tắc tĩnh.
  2. Hết cửa sổ ổn định.
- **Đầu ra yêu cầu:**
  - UC-20.O1. Ở bước 1, chỉ kết quả của quy tắc tĩnh được ghi nhận; không có kết quả bất thường theo dải; không ghi điểm học.
  - UC-20.O2. Ở bước 2, lần đo chốt được đánh giá bất thường và ghi làm điểm học.

### 4.6. F-06. Phát hiện bằng quy tắc cố định

#### UC-21. Các quy tắc không cần lịch sử
- **Nguồn:** mục 5, mục 8 (Bảng 3, đoạn mở đầu). **Phụ thuộc:** Q-51.
- **Dữ liệu kiểm thử và đầu ra yêu cầu:**

| Mã | Tình huống | Đầu ra yêu cầu |
|---|---|---|
| UC-21.O1 | Kỳ có bản ghi trùng khóa | Vi phạm ngưỡng cố định "gần 0" (mức cụ thể: Q-51) |
| UC-21.O2 | Cấu trúc bảng khác phiên bản trước: đổi tên cột, đổi kiểu dữ liệu | Vi phạm; nêu rõ phần khác biệt |
| UC-21.O3 | Có 1 cột nghi chứa dữ liệu cá nhân chưa gắn nhãn | Vi phạm, vì giá trị yêu cầu bằng 0 |
| UC-21.O4 | Có bản ghi mang mã đơn vị hành chính đã hết hiệu lực | Vi phạm khi đối chiếu với danh mục đơn vị hành chính hiện hành |
| UC-21.O5 | Số giá trị khác nhau của mã tỉnh là 33, so với danh mục 34 tỉnh, thành phố | Vi phạm; nêu mã bị thiếu |
| UC-21.O6 | Token hoặc chứng thư kết nối còn ít ngày trước hạn | Cảnh báo trước khi hết hạn (số ngày báo trước: Q-51) |
| UC-21.O7 | Các trường hợp trên ở trạng thái hợp lệ | PASS; không cần điểm lịch sử |

### 4.7. F-07. Phát hiện bằng ngưỡng tự học hoặc dự báo

Quy tắc chung áp dụng cho UC-22 đến UC-35:
- mỗi kỳ chỉ dùng lần đo chốt;
- bỏ điểm loại trừ và điểm trước mốc đặt lại baseline;
- metric so theo thứ cần ít nhất 5 điểm cùng thứ và dùng tối đa 12 điểm cùng thứ gần nhất;
- hệ số k theo Tier: Tier 1 là 3,5; Tier 2 đến Tier 4 là 4 (chờ xác nhận, Q-42).

#### UC-22. LW-01: Khối lượng của kỳ tăng hoặc giảm bất thường
- **Nguồn:** Bảng 3 LW-01. **Phụ thuộc:** Q-01 (cách tính σ), Q-42.
- **Dữ liệu kiểm thử:** Có 14 điểm hợp lệ cùng thứ.
- **Đầu ra yêu cầu:**
  - UC-22.O1. Dải được tính bằng MAD theo thứ trên 12 điểm gần nhất; 2 điểm cũ nhất không được dùng.
  - UC-22.O2. Bảng Tier 3 lấy số hàng từ thống kê hệ thống; bảng Tier 4 không có monitor này.
  - UC-22.O3. Giá trị dự kiến của LW-01 được cung cấp làm khối lượng dự kiến cho LW-04 (UC-28).

#### UC-23. LW-06: Tỷ lệ null tăng đột ngột (theo Ví dụ 2 của Báo cáo)
- **Nguồn:** mục 8 (Ví dụ 2), Bảng 3 LW-06. **Phụ thuộc:** Q-01 (repo đang dùng DEC-21 `pooled`, khác cách tính σ của Ví dụ 2; đầu ra O1–O3 tính theo Báo cáo), Q-42.
- **Dữ liệu kiểm thử:**
  - Kỳ 30/11, thứ Hai, bảng Tier 1.
  - Lịch sử gồm 6 thứ Hai, không có điểm loại trừ: 1,80%; 1,86%; 2,00%; 2,06%; 2,20%; 2,26%.
  - Giá trị hôm nay: 7,30%.
- **Luồng:** Đánh giá kỳ 30/11 sau khi đã qua cửa sổ ổn định `[SM-03 → FAIL]`.
- **Đầu ra yêu cầu:**
  - UC-23.O1. m = 2,03%; MAD = 0,17; σ = 1,4826 × 0,17 ≈ 0,25.
  - UC-23.O2. Dải với k = 3,5 là khoảng 1,15–2,91%.
  - UC-23.O3. z ≈ 21; kết quả FAIL.
  - UC-23.O4. Chỉ các thứ Hai được đưa vào tính; điểm của ngày khác trong tuần không tham gia.

#### UC-24. Trường hợp MAD bằng 0
- **Nguồn:** Bảng 3 (quy tắc chung).
- **Dữ liệu kiểm thử:** Lịch sử cùng thứ có hơn một nửa số điểm bằng đúng trung vị, các điểm còn lại khác trung vị.
- **Đầu ra yêu cầu:**
  - UC-24.O1. σ = 1,2533 × trung bình |x − m|.
  - UC-24.O2. Không xảy ra lỗi chia cho 0; không có dải độ rộng 0 gây báo động với mọi giá trị khác trung vị.

#### UC-25. Metric tỷ lệ có mẫu số nhỏ
- **Nguồn:** mục 8 (bảng Các loại metric khác), Bảng 3. **Phụ thuộc:** Q-41.
- **Luồng:** Đánh giá kỳ có mẫu số dưới mức tối thiểu `[SM-03.T4]`.
- **Đầu ra yêu cầu:**
  - UC-25.O1. Kỳ không được đánh giá và không phát sinh cảnh báo; dải không bị nới (Q-56).
  - UC-25.O2. Tỷ lệ của kỳ được tính bằng tổng tử số chia tổng mẫu số.

#### UC-26. LW-02: Thiếu dữ liệu của một phân đoạn (theo Tình huống 2)
- **Nguồn:** mục 1 (Tình huống 2), Bảng 3 LW-02.
- **Dữ liệu kiểm thử:**
  - Danh mục kỳ vọng gồm 34 tỉnh, thành phố.
  - Lịch sử của Lào Cai khoảng 1,83 triệu hàng mỗi kỳ.
  - Kỳ kiểm thử: không có dòng nào của Lào Cai; tổng bảng khoảng 124,2 triệu hàng (giảm khoảng 1,5%).
- **Đầu ra yêu cầu:**
  - UC-26.O1. Lào Cai được ghi giá trị 0, không bị bỏ trống.
  - UC-26.O2. Phân đoạn Lào Cai cho kết quả vi phạm theo dải riêng của phân đoạn đó.
  - UC-26.O3. Mỗi tỉnh có một chuỗi và một dải riêng.
  - UC-26.O4. Kết quả có ngay sau batch của kỳ đó, trước khi báo cáo sáng chạy.
  - UC-26.O5. Bảng Tier 2 chỉ theo dõi một chiều phân đoạn chính.

#### UC-27. LW-03: Dữ liệu về trễ hoặc không về
- **Nguồn:** Bảng 3 LW-03.
- **Luồng:** Thu độ trễ theo lịch trong một ngày không có batch (UC-10).
- **Đầu ra yêu cầu:**
  - UC-27.O1. Độ trễ được so đồng thời với hai mốc:
    - dải học cùng thứ (MAD);
    - hạn có dữ liệu của bảng, là ngưỡng cố định.
  - UC-27.O2. Vượt hạn thì vi phạm, kể cả khi giá trị vẫn nằm trong dải học.
  - UC-27.O3. Monitor áp dụng cho mọi Tier.

#### UC-28. LW-04: Batch có nguy cơ xong sau hạn (theo Ví dụ 1)
- **Nguồn:** mục 8 (Ví dụ 1), Bảng 3 LW-04. **Phụ thuộc:** Q-48, Q-59, Q-61.
- **Dữ liệu kiểm thử:** Khối lượng dự kiến 126 triệu hàng; hạn 05:00. Các lần đo:

| Thời điểm | Tiến độ | Tốc độ gần nhất |
|---|---|---|
| 01:30 | 8% | 8,4 nghìn hàng/giây |
| 02:30 | 30% | 6,7 nghìn hàng/giây |
| 03:30 | 50% | 7,1 nghìn hàng/giây |
| 05:00 | 82% | — |
| 05:50 | 100% | — |

- **Luồng và chuyển trạng thái:**

| Bước | Thời điểm | ETA yêu cầu | Trạng thái |
|---|---|---|---|
| 1 | 01:30 | ≈ 05:20 (trễ 20 phút) | `[SM-05: Đang chạy, đúng hạn → Có nguy cơ]` |
| 2 | 02:30 | ≈ 06:10 (trễ 70 phút) | `[SM-05: Có nguy cơ → Đã mở sự cố]` |
| 3 | 03:30 | ≈ 05:58 (trễ 58 phút) | `[SM-05.T4]` |
| 4 | 05:00 | — | `[SM-05.T5]` |
| 5 | 05:50 | — | `[SM-05.T6]` |

- **Đầu ra yêu cầu:**
  - UC-28.O1. ETA = thời điểm hiện tại + (khối lượng dự kiến − số hàng đã nạp) / tốc độ gần nhất. Sai lệch so với các giá trị trong bảng không quá một phút.
  - UC-28.O2. Ở bước 1, chưa mở sự cố.
  - UC-28.O3. Ở bước 2, sự cố được mở; thông báo gửi owner pipeline và bên dùng báo cáo sáng.
  - UC-28.O4. Cảnh báo dựa trên xu hướng ETA qua nhiều lần đo, không dựa trên một lần đo duy nhất.
  - UC-28.O5. Ở bước 4, báo cáo phía sau được gắn nhãn "chưa đủ dữ liệu" và không bị chặn (Q-57).
  - UC-28.O6. Monitor áp dụng cho Tier 1; Tier 2 chỉ áp dụng khi bảng có hạn cứng.
  - UC-28.O7. Khi tốc độ dao động mạnh giữa các lần đo, tốc độ gần nhất được làm trơn bằng EWMA (hệ số: Q-48).

#### UC-29. LW-05: Batch chạy chậm dần
- **Nguồn:** Bảng 3 LW-05. **Phụ thuộc:** Q-49.
- **Đầu ra yêu cầu:**
  - UC-29.O1. Giờ batch xong và thời gian chạy được so với lịch sử cùng thứ bằng MAD.
  - UC-29.O2. Khi chuỗi có xu hướng dài hạn, phương pháp tách xu hướng được dùng (đối chiếu UC-35).
  - UC-29.O3. Monitor chỉ áp dụng cho bảng có số quan hệ lineage đạt ngưỡng (ngưỡng: Q-49).

#### UC-30. LW-07: Tỷ lệ null tăng dần qua nhiều tuần
- **Nguồn:** mục 8, Bảng 3 LW-07, mục 9.
- **Dữ liệu kiểm thử:** Chuỗi null rate của bảng Tier 1. Mỗi điểm đều nằm trong dải MAD của UC-23, nhưng phần dư so với trung vị cùng thứ dương liên tục qua nhiều tuần.
- **Đầu ra yêu cầu:**
  - UC-30.O1. CUSUM được tính trên phần dư so với trung vị cùng thứ.
  - UC-30.O2. σ lấy từ MAD của phần dư gộp trong 56 ngày gần nhất.
  - UC-30.O3. Tham số k = 0,5; mỗi phần dư bị chặn ở ±3σ.
  - UC-30.O4. Cảnh báo phát sinh khi tổng tích lũy vượt h = 5, dù không có điểm nào đơn lẻ vượt dải.
  - UC-30.O5. Monitor chỉ áp dụng cho Tier 1.

#### UC-31. LW-08: Tổng giá trị cột nghiệp vụ lệch
- **Nguồn:** Bảng 3 LW-08.
- **Đầu ra yêu cầu:**
  - UC-31.O1. Tổng của kỳ được so với lịch sử cùng thứ bằng MAD (áp dụng cho Tier 1).
  - UC-31.O2. Đối soát với số liệu hệ thống nguồn là một quy tắc riêng, có kết quả riêng. Tier 2 chỉ áp dụng khi có dữ liệu đối soát.

#### UC-32. LW-09: Cơ cấu phân phối thay đổi
- **Nguồn:** mục 8 (bảng Các loại metric khác), Bảng 3 LW-09.
- **Dữ liệu kiểm thử:**
  - (a) Cơ cấu tham chiếu 60/30/10; cơ cấu kỳ hiện tại 45/35/20.
  - (b) Bổ sung một nhóm có tỷ lệ 0,5% ở kỳ hiện tại và bằng 0 ở kỳ tham chiếu.
- **Đầu ra yêu cầu:**
  - UC-32.O1. Với (a), PSI = Σ (a − e) × ln(a / e) ≈ 0,12. Giá trị này vượt mốc 0,1 (cần theo dõi) và dưới mốc 0,25 (thay đổi lớn).
  - UC-32.O2. Phân phối tham chiếu là bốn tuần gần nhất cùng thứ.
  - UC-32.O3. Với (b), nhóm có tỷ lệ dưới 1% hoặc bằng 0 ở một phía được gộp vào nhóm "Khác" trước khi tính; phép tính không lỗi do ln(0).
  - UC-32.O4. Hai mốc 0,1 và 0,25 có thể cấu hình lại theo từng bảng.

#### UC-33. LW-10: Tỷ lệ hàng vào / ra của bước biến đổi
- **Nguồn:** Bảng 3 LW-10, mục 9.
- **Dữ liệu kiểm thử:**
  - (a) Bước join quan hệ nhiều-1, sau lỗi khóa trùng có số hàng ra lớn hơn số hàng vào.
  - (b) Bước join nhiều-nhiều có lịch sử tỷ lệ ổn định, kỳ hiện tại lệch mạnh.
- **Đầu ra yêu cầu:**
  - UC-33.O1. Với (a), vi phạm ngưỡng cố định "tỷ lệ ra/vào không vượt 1" ngay sau lần chạy đầu tiên.
  - UC-33.O2. Với (b), vi phạm theo dải MAD cùng thứ của tỷ lệ.
  - UC-33.O3. Phạm vi áp dụng: Tier 1 mọi bước biến đổi; Tier 2 chỉ bước join trên cột khóa; Tier 3–4 không áp dụng.

#### UC-34. LW-11: Dung lượng lưu trữ sắp đầy
- **Nguồn:** Bảng 3 LW-11.
- **Dữ liệu kiểm thử:** Chuỗi dung lượng theo ngày. Tốc độ tăng trong 7 ngày gần nhất nhanh hơn tốc độ tăng trong 30 ngày.
- **Đầu ra yêu cầu:**
  - UC-34.O1. Tốc độ tăng là độ dốc hồi quy tuyến tính, tính trên hai cửa sổ 7 ngày và 30 ngày.
  - UC-34.O2. Số ngày còn lại = (dung lượng tối đa − dung lượng hiện tại) / tốc độ tăng. Lấy kết quả nhỏ hơn trong hai cửa sổ.
  - UC-34.O3. Báo khi còn dưới 14 ngày; nâng mức nghiêm trọng khi còn dưới 3 ngày.

#### UC-35. Thay phương pháp dự báo không đổi cách cảnh báo
- **Nguồn:** mục 7 (Khối phát hiện), mục 8.
- **Luồng:** Cùng một chuỗi có xu hướng dài hạn được đánh giá lần lượt bằng MAD theo thứ, STL và Holt-Winters.
- **Đầu ra yêu cầu:**
  - UC-35.O1. Mọi phương pháp đều trả về dải dự báo cùng một dạng.
  - UC-35.O2. Ngưỡng cảnh báo được tính riêng và nới theo Tier; ngưỡng không thay đổi khi đổi phương pháp.

### 4.8. F-08. Xử lý cảnh báo và sự cố

#### UC-36. Chỉ mở sự cố khi bất thường kéo dài
- **Nguồn:** mục 7 (Giao diện theo dõi), mục 8. **Phụ thuộc:** Q-46.
- **Dữ liệu kiểm thử:** Monitor được cấu hình N lần đo liên tiếp. Hình 6 của Báo cáo minh họa với N = 3.
- **Luồng:**
  1. Có 1 điểm ngoài dải, kế tiếp là 1 điểm trong dải.
  2. Có N điểm liên tiếp ngoài dải `[SM-04: — → Mới]`.
- **Đầu ra yêu cầu:**
  - UC-36.O1. Bước 1 không mở sự cố.
  - UC-36.O2. Bước 2 mở đúng một sự cố.

#### UC-37. Gom cảnh báo cùng bảng, cùng kỳ, cùng nguồn gốc
- **Nguồn:** mục 7 (Giao diện theo dõi), mục 8.
- **Dữ liệu kiểm thử:** Trong một lần nạp, 3 cột của cùng bảng cùng tăng tỷ lệ null.
- **Đầu ra yêu cầu:**
  - UC-37.O1. Có 1 sự cố; sự cố liệt kê đủ 3 cảnh báo.
  - UC-37.O2. Số cảnh báo và số sự cố được đếm riêng (đối chiếu UC-51).

#### UC-38. Sự cố con theo lineage
- **Nguồn:** mục 7 (Khối xử lý cảnh báo, Hình 4).
- **Dữ liệu kiểm thử:** Theo Hình 4: 9 cảnh báo trên 6 bảng, có quan hệ lineage giữa các bảng.
- **Luồng:** Bảng phía trước có sự cố mở; các bảng phía sau phát sinh cảnh báo `[SM-04.T2]`.
- **Đầu ra yêu cầu:**
  - UC-38.O1. Gom thành 2 sự cố gốc; 5 cảnh báo ở 4 bảng phía sau được gắn làm sự cố con.
  - UC-38.O2. Chỉ sự cố gốc được gửi thông báo tới owner; sự cố con không gửi thông báo riêng.

#### UC-39. Gắn bất thường mới vào sự cố đang mở
- **Nguồn:** mục 8.
- **Luồng:**
  1. Sự cố đang mở.
  2. Bất thường mới cùng nguồn gốc xuất hiện ở kỳ đo thứ 2 kể từ lần bất thường gần nhất `[SM-04.T3]`.
  3. Một bất thường khác cùng nguồn gốc xuất hiện ở kỳ đo thứ 3.
- **Đầu ra yêu cầu:**
  - UC-39.O1. Bước 2 không mở sự cố mới; bất thường được gắn vào sự cố đang mở.
  - UC-39.O2. Bước 3 mở sự cố mới, theo quy tắc "trong vòng 2 kỳ đo".

#### UC-40. Tính mức ưu tiên
- **Nguồn:** mục 8 (Mức ưu tiên và xử lý sự cố). **Phụ thuộc:** Q-44.
- **Dữ liệu kiểm thử:** Tổ hợp 4 mức nghiêm trọng × 4 Tier.
- **Đầu ra yêu cầu:**
  - UC-40.O1. Mức ưu tiên khớp ma trận sau:

    | Nghiêm trọng \ Tier | 1 | 2 | 3 | 4 |
    |---|---|---|---|---|
    | Rất cao | P1 | P1 | P2 | P3 |
    | Cao | P1 | P2 | P3 | P4 |
    | Trung bình | P2 | P3 | P4 | P4 |
    | Thấp | P3 | P4 | P4 | P4 |

  - UC-40.O2. Sai lệch rất lớn nâng mức nghiêm trọng lên một bậc trước khi tra ma trận. Mức nghiêm trọng mặc định và ngưỡng "rất lớn" do đơn vị vận hành tự xác định (Q-45); giá trị hiện hành: cột mức nghiêm trọng trong danh mục monitor và DEC-13.

#### UC-41. Vòng đời 4 trạng thái và đóng sự cố có nhãn
- **Nguồn:** mục 8. **Phụ thuộc:** Q-53.
- **Luồng:** Lần lượt thực hiện tiếp nhận → giao người xử lý → đóng `[SM-04.T4 → T5 → T6]`.
- **Đầu ra yêu cầu:**
  - UC-41.O1. Trạng thái đi đúng thứ tự: mới → đã tiếp nhận → đã giao người xử lý → đã xử lý.
  - UC-41.O2. Không cho đóng khi thiếu nguyên nhân gốc, hoặc khi lý do đóng không thuộc 4 giá trị: đã sửa / báo động giả / thay đổi có chủ đích / không xử lý.
  - UC-41.O3. Lý do đóng được lưu làm nhãn phản hồi cho lần tính sau (đối chiếu UC-44).

#### UC-55. Quá hạn và chuyển cấp
- **Nguồn:** mục 8 (Mức ưu tiên và xử lý sự cố). **Phụ thuộc:** Q-44 (giá trị tự đặt tại mục 5.1).
- **Dữ liệu kiểm thử:** Sự cố P1 mở lúc 05:52. Thời hạn tiếp nhận P1 là 30 phút, thời hạn xử lý xong P1 là 240 phút, chuyển cấp sau 30 phút quá hạn.
- **Luồng:**
  1. Kiểm tra cờ lúc 06:22 và 06:23 khi sự cố chưa được tiếp nhận `[SM-04.T7]`.
  2. Kiểm tra lúc 06:53 khi sự cố vẫn chưa được tiếp nhận `[SM-04.T9]`.
  3. Tiếp nhận lúc 07:00; kiểm tra lúc 07:05.
  4. Kiểm tra lúc 09:52 và 09:53 khi sự cố chưa đóng `[SM-04.T8]`.
- **Đầu ra yêu cầu:**
  - UC-55.O1. Lúc 06:22 chưa có cờ "Quá hạn"; lúc 06:23 có cờ.
  - UC-55.O2. Lúc 06:53 sự cố được chuyển cấp; người nhận: Phụ thuộc Q-44.6.
  - UC-55.O3. Sau khi tiếp nhận, lúc 07:05 cờ "Quá hạn" được gỡ.
  - UC-55.O4. Lúc 09:52 chưa có cờ; lúc 09:53 có cờ "Quá hạn" dù sự cố đã tiếp nhận.
  - UC-55.O5. Cờ "Quá hạn" không tự đóng sự cố và không đổi trạng thái sự cố.
  - UC-55.O6. Sự cố P4 không mang cờ "Quá hạn" vì P4 không có thời hạn.

### 4.9. F-09. Thông báo và gắn nhãn dữ liệu phía sau

#### UC-42. Định tuyến thông báo theo mức ưu tiên
- **Nguồn:** mục 8, mục 5 (bảng Monitor × Tier, dòng "Báo cho ai"), mục 10. **Phụ thuộc:** Q-44, Q-58.
- **Đầu ra yêu cầu:**
  - UC-42.O1. Hành động theo mức ưu tiên:

    | Ưu tiên | Hành động |
    |---|---|
    | P1 | Báo người trực và kênh chat |
    | P2 | Báo kênh chat và tạo ticket |
    | P3 | Gom vào bản tổng hợp hằng ngày |
    | P4 | Chỉ hiển thị trên dashboard và điểm chất lượng; không gửi thông báo |

  - UC-42.O2. Người nhận theo Tier:

    | Tier | Người nhận |
    |---|---|
    | 1 | Chủ sở hữu và người dùng phía sau |
    | 2 | Chủ sở hữu |
    | 3 | Bản tin hằng ngày |
    | 4 | Báo cáo tuần |

  - UC-42.O3. Thông báo kèm hướng dẫn xử lý và danh sách chỉ số bị ảnh hưởng.
  - UC-42.O4. Sự cố con không phát sinh thông báo.
  - UC-42.O5. Bản tin hằng ngày (P3) gửi lúc 08:00; báo cáo tuần (Tier 4) gửi lúc 08:00 thứ Hai (Q-58.4, tự đặt).
  - UC-42.O6. Thông báo gửi thất bại được gửi lại ở chu kỳ sau, tối đa 3 lần. Sau lần thứ 3 vẫn thất bại thì bản ghi giữ trạng thái thất bại kèm lỗi; kênh dự phòng: Phụ thuộc Q-58.7.
  - UC-42.O7. Nội dung thông báo chỉ gồm tên bảng, tên cột, mã chỉ số và giá trị tổng hợp; không chứa giá trị dòng dữ liệu (Q-58.6, tự đặt).

#### UC-43. Gắn nhãn dữ liệu phía sau khi có P1
- **Nguồn:** mục 6, mục 8 (Ví dụ 1); quyết định Q-57.
- **Luồng:** Bảng phía trước có sự cố P1 đang mở; bảng hoặc báo cáo phía sau chuẩn bị publish.
- **Đầu ra yêu cầu:**
  - UC-43.O1. Bảng hoặc báo cáo phía sau được gắn nhãn "chưa đủ dữ liệu"; việc publish không bị chặn. Áp dụng cho mọi sự cố P1, không phân biệt bảng có hạn cứng hay không (Q-44.7, tự đặt).
  - UC-43.O2. Bảng không có quan hệ lineage với bảng đang lỗi không bị gắn nhãn.
  - UC-43.O3. Sự cố P2–P4 không gây gắn nhãn.
  - UC-43.O4. Nhãn được gỡ khi sự cố P1 được đóng.

### 4.10. F-10. Phản hồi, lịch nghiệp vụ và khai báo trước

#### UC-44. Nhãn đóng điều chỉnh lịch sử học
- **Nguồn:** mục 7 (Khối phát hiện), mục 8.
- **Luồng:**
  - (a) Đóng sự cố với lý do "đã sửa" `[SM-02.T5]`.
  - (b) Đóng sự cố với lý do "thay đổi có chủ đích", là thay đổi lâu dài.
  - (c) Đóng sự cố với lý do "báo động giả".
- **Đầu ra yêu cầu:**
  - UC-44.O1. (a): các điểm của sự cố bị loại khỏi lần tính sau.
  - UC-44.O2. (b): baseline được đặt lại `[SM-02.T6]`.
  - UC-44.O3. (c): điểm được giữ trong lịch sử học.

#### UC-45. Lịch nghiệp vụ và khai báo trước nạp bù, bảo trì
- **Nguồn:** mục 3 (Bảng 2), mục 10. **Phụ thuộc:** Q-52.
- **Dữ liệu kiểm thử:** Lịch nghiệp vụ có ngày lễ, ngày nghỉ bù, ngày làm bù. Có một đợt nạp bù được khai báo trước.
- **Đầu ra yêu cầu:**
  - UC-45.O1. Ngày lễ, nghỉ bù, làm bù được loại khỏi huấn luyện và áp ngưỡng riêng.
  - UC-45.O2. Đợt nạp bù đã khai báo không sinh cảnh báo; kỳ nạp bù mang cờ loại trừ.

### 4.11. F-11. Học máy

#### UC-46. Phân loại cảnh báo
- **Nguồn:** mục 8 (Khi nào dùng học máy).
- **Đầu ra yêu cầu:**
  - UC-46.O1. Mỗi cảnh báo có xác suất là sự cố thật, học từ lý do đóng của các sự cố trước.
  - UC-46.O2. Cảnh báo xác suất thấp được đưa vào bản tin thay vì gửi riêng.
  - UC-46.O3. Không áp dụng phân loại cho P1: cảnh báo P1 luôn đi theo UC-42.

#### UC-47. Bất thường nhiều chiều
- **Nguồn:** mục 8.
- **Dữ liệu kiểm thử:** Bảng Tier 1 có nhiều metric cùng kỳ, mỗi metric vẫn nằm trong dải nhưng tổ hợp độ lệch z bất thường. Thêm một bảng Tier 2 có cùng hiện tượng.
- **Đầu ra yêu cầu:**
  - UC-47.O1. Bảng Tier 1 phát sinh cảnh báo mức thấp.
  - UC-47.O2. Bảng Tier 2 không phát sinh cảnh báo.

#### UC-48. Thành phần học máy chạy thử song song
- **Nguồn:** mục 8. **Phụ thuộc:** Q-50.
- **Đầu ra yêu cầu:**
  - UC-48.O1. Mỗi thành phần chạy song song với cách làm thống kê.
  - UC-48.O2. Thành phần chỉ được bật khi kết quả tốt hơn cách làm thống kê.
  - UC-48.O3. Thành phần chỉ dùng số liệu tổng hợp; không đọc dữ liệu thô.

### 4.12. F-12. Tích hợp catalog

#### UC-49. Bốn thao tác qua lớp tích hợp trung lập
- **Nguồn:** mục 7 (mở đầu, Khối điều phối, bảng Khối xử lý cảnh báo).
- **Luồng:** Từ catalog lần lượt thực hiện:
  - tạo hoặc sửa monitor;
  - xóa monitor;
  - gợi ý monitor;
  - yêu cầu tính lại.
- **Đầu ra yêu cầu:**
  - UC-49.O1. Bốn thao tác đều được thực hiện thành công:
    - tạo hoặc sửa monitor: monitor theo SM-01.T1/T2;
    - xóa monitor: theo SM-01.T8;
    - gợi ý monitor: trả về danh sách monitor theo Tier;
    - yêu cầu tính lại: đi qua hàng đợi như UC-12.
  - UC-49.O2. Engine nhận owner, mức quan trọng và lineage từ catalog qua khối điều phối.
  - UC-49.O3. Sự cố được đồng bộ sang catalog khi catalog có hỗ trợ.

### 4.13. F-13. Giao diện theo dõi

#### UC-50. Màn hình theo dõi một monitor
- **Nguồn:** mục 7 (Giao diện theo dõi, Hình 6).
- **Đầu ra yêu cầu:**
  - UC-50.O1. Màn hình hiển thị chuỗi chỉ số và dải dự báo theo thứ trong tuần; dải của ngày cuối tuần khác dải ngày thường.
  - UC-50.O2. Điểm ngoài dải được đánh dấu.
  - UC-50.O3. Thời điểm mở sự cố được thể hiện trên chuỗi.

#### UC-51. Màn hình cảnh báo và sự cố theo bảng
- **Nguồn:** mục 7 (Hình 7).
- **Đầu ra yêu cầu:**
  - UC-51.O1. Số cảnh báo và số sự cố được đếm riêng.
  - UC-51.O2. Các cảnh báo cùng nguyên nhân hiển thị trong một sự cố.
  - UC-51.O3. Sự cố đã đóng hiển thị nhãn phản hồi.

### 4.14. F-14. Kịch bản đầu-cuối

Các kịch bản dưới đây kiểm tra thước đo hiệu quả mà Báo cáo nêu: **thời gian từ lúc lỗi phát sinh đến lúc phát hiện**.

#### UC-52. Tình huống 1: batch nạp trễ
- **Nguồn:** mục 1 (Tình huống 1), mục 8 (Ví dụ 1).
- **Dữ liệu kiểm thử:**
  - File nguồn đến lúc 01:10 (muộn 40 phút so với 00:30).
  - Tốc độ giảm khoảng 20% từ 02:00.
  - Hạn 05:00. Batch xong lúc 05:50.
- **Luồng:** Thực hiện UC-28 trên toàn bộ diễn biến.
- **Đầu ra yêu cầu:**
  - UC-52.O1. Engine phát hiện lúc 02:30; thời gian phát hiện là 1 giờ 20 phút tính từ 01:10.
  - UC-52.O2. Báo cáo sáng được gắn nhãn "chưa đủ dữ liệu" trước khi người dùng mở (Q-57).
  - UC-52.O3. Không có job nào báo lỗi trong suốt kịch bản; mọi phát hiện đến từ metric.

#### UC-53. Tình huống 2: một tỉnh mất dữ liệu nhiều ngày
- **Nguồn:** mục 1 (Tình huống 2).
- **Luồng:** Thực hiện UC-26 trong 7 kỳ liên tiếp.
- **Đầu ra yêu cầu:**
  - UC-53.O1. Phát hiện ngay sau batch của ngày 1, khoảng 04:35, trước báo cáo sáng 05:00.
  - UC-53.O2. Các kỳ từ ngày 2 đến ngày 7 được gắn vào sự cố đang mở theo UC-39, hoặc mở sự cố mới theo đúng quy tắc 2 kỳ đo.
  - UC-53.O3. Monitor tổng số hàng toàn bảng không phát sinh vi phạm, vì mức giảm khoảng 1,5% nằm trong dao động thường ngày.

#### UC-54. Nguồn đổi tên cột: nhiều tín hiệu, một sự cố
- **Nguồn:** mục 9 (Một sự cố thường kích hoạt nhiều monitor).
- **Luồng:** Nguồn đổi tên cột địa chỉ; job vẫn chạy; cột đích thành null.
- **Đầu ra yêu cầu:**
  - UC-54.O1. Bốn tín hiệu xuất hiện:
    - cấu trúc bảng thay đổi;
    - tỷ lệ null của cột tăng;
    - trường bắt buộc bị trống;
    - số hàng hợp lệ ở bảng phía sau giảm.
  - UC-54.O2. Bốn tín hiệu được gom về một sự cố gốc theo lineage.
  - UC-54.O3. Người nhận chỉ nhận một thông báo, kèm danh sách chỉ số bị ảnh hưởng.
  - UC-54.O4. Monitor null của cột học lại từ đầu theo UC-08.

## 5. ĐIỂM CẦN XÁC NHẬN

Các mã Q tiếp nối dãy Q-01 đến Q-38 đã dùng trong các tài liệu khác của repo.

| ID | Nội dung cần xác nhận | Hiện trạng trong Báo cáo | Phần chịu ảnh hưởng | Q/DEC liên quan | Trạng thái |
|---|---|---|---|---|---|
| Q-39 | Ngưỡng và thời lượng của "sai số dự báo cao kéo dài" để chuyển monitor về SHADOW | Chưa nêu | SM-01.T5, UC-07 | DEC-15 | Chưa xác định |
| Q-40 | Điều kiện SHADOW → Hoạt động đối với metric không so theo thứ (ETA, PSI, CUSUM, dung lượng) | Chỉ nêu cho metric so theo thứ | SM-01.T4, UC-06 | DEC-14 | Chưa xác định |
| Q-41 | Mẫu số tối thiểu của metric dạng tỷ lệ | Ghi "chưa xác định" | SM-03.T4, UC-25 | Q-05, DEC-06 | Chưa xác định |
| Q-42 | Hệ số k theo Tier (Tier 1 = 3,5; Tier 2–4 = 4) | Ghi "chờ xác nhận" | UC-22, UC-23, UC-35 | Q-02, DEC-01 | Chờ xác nhận |
| Q-43 | Tiêu chí và ngưỡng điểm xếp Tier | Ghi "đang là đề xuất, chờ thống nhất" | SM-06, UC-01, UC-02 | Q-04, Q-17, DEC-16 | Tự đặt 16/12/2026, chờ xác nhận (RN-11). Giá trị: `dq_ew/README.md` mục 4.6 |
| Q-44 | Ma trận ưu tiên, hành động, thời hạn tiếp nhận và xử lý | Ghi "đề xuất, chờ phê duyệt"; thời hạn chưa có giá trị | UC-40, UC-42 | — | Tự đặt 16/12/2026, chờ xác nhận (RN-11). Giá trị: `dq_ew/README.md` mục 4.6 |
| Q-45 | Mức nghiêm trọng mặc định của từng loại kiểm tra; ngưỡng "sai lệch rất lớn" để nâng bậc; ranh giới WARN/FAIL của từng phương pháp | Chưa nêu | SM-03, UC-40 | Q-03, DEC-02, DEC-13 | Đã xác nhận 16/12/2026: đơn vị vận hành tự xác định; dùng giá trị hiện hành (DEC-02, DEC-13, cột mức nghiêm trọng trong danh mục monitor) |
| Q-46 | Số lần đo liên tiếp để mở sự cố, theo từng monitor | Ghi "cấu hình cho monitor"; Hình 6 minh họa 3 điểm | SM-04.T1, UC-36 | DEC-03 | Chưa xác định |
| Q-47 | Độ dài cửa sổ ổn định của từng tài sản | Chưa nêu | SM-02.T3, UC-20 | Q-05, DEC-11 | Chưa xác định |
| Q-48 | Hệ số làm trơn EWMA cho tốc độ nạp (LW-04) | Ghi "chưa xác định" | UC-28 | Q-05, DEC-09 | Chưa xác định |
| Q-49 | Ngưỡng số quan hệ lineage để áp dụng LW-05 | Ghi "chưa xác định" | UC-29 | — | Chưa xác định |
| Q-50 | Điều kiện bật từng thành phần học máy | Ghi "chưa xác định" | UC-48 | — | Chưa xác định |
| Q-51 | Ngưỡng "gần 0" cho trùng khóa; số ngày báo trước hạn token hoặc chứng thư | Chưa nêu giá trị | UC-21 | — | Chưa xác định |
| Q-52 | Ngưỡng riêng áp dụng cho ngày lễ, nghỉ bù, làm bù | Nêu có ngưỡng riêng, chưa có giá trị | UC-45 | DEC-18 | Chưa xác định |
| Q-53 | Có cho phép bỏ qua bước (ví dụ: mới → đã xử lý) hoặc quay lại trạng thái trước của sự cố không | Chỉ nêu bốn trạng thái | SM-04, UC-41 | — | Chưa xác định |
| Q-54 | Cách xử lý sự cố con khi sự cố gốc đóng: tự đóng, giữ mở, hay chuyển thành sự cố gốc | Chưa nêu | SM-04, UC-38 | — | Chưa xác định |
| Q-55 | Giới hạn bộ nhớ, thời gian chạy, số truy vấn đồng thời của nhóm tài nguyên dùng cho truy vấn đo | Chưa có giá trị | UC-17 | Q-30 | Tự đặt 16/12/2026, chờ xác nhận (RN-11). Giá trị: `dq_ew/README.md` mục 4.6 |
| Q-56 | Chọn hành vi khi chưa đủ dữ liệu để đánh giá (xem chi tiết bên dưới bảng) | Mâu thuẫn giữa các mục của Báo cáo | SM-01.T4, SM-03.T4, UC-06, UC-25 | — | Đã xác nhận 16/12/2026: chỉ chạy thử, không gửi cảnh báo, không dùng ngưỡng nới rộng |
| Q-57 | Báo cáo phía sau bị **chặn** hay được **gắn nhãn "chưa đủ dữ liệu"** | Ví dụ 1 ghi "chặn hoặc gắn nhãn"; bảng hành động P1 ghi "chặn" | SM-05.T5, UC-28, UC-43, UC-52 | Q-13 | Đã xác nhận 16/12/2026: gắn nhãn, không chặn |
| Q-58 | Danh sách người trực, kênh chat, hệ thống ticket và người nhận bản tin | Chưa nêu | UC-42 | Q-20, Q-27 | Tự đặt 16/12/2026, chờ xác nhận (RN-11). Giá trị: `dq_ew/README.md` mục 4.6 |
| Q-59 | Sự cố trễ batch đóng tự động khi batch xong và báo cáo chạy lại, hay do người xử lý đóng | Chưa nêu chủ thể | SM-05.T6, UC-28 | — | Chưa xác định |
| Q-60 | Monitor quy tắc cố định có phải chạy SHADOW trước khi gửi cảnh báo không | Mục 5 ghi "monitor mới chạy thử", không phân biệt loại monitor | SM-01, UC-04, UC-21 | — | Chưa xác định |
| Q-61 | Quy tắc chuyển từ "có nguy cơ" sang "mở sự cố" theo xu hướng ETA (số lần đo, mức trễ); xử lý khi ETA trở lại trước hạn | Chỉ nêu "cảnh báo theo xu hướng ETA qua nhiều lần đo" | SM-05.T3, SM-05.T7, UC-28 | — | Chưa xác định |

Chi tiết Q-56. Các mục của Báo cáo nêu ba cách xử lý khác nhau:
- Mục 8, Ví dụ 2: chưa đủ điểm thì monitor chỉ chạy thử, không gửi cảnh báo.
- Mục 10: trong thời gian chờ đủ lịch sử, dùng ngưỡng nới rộng.
- Bảng 3: kỳ có mẫu số dưới mức tối thiểu thì không được đánh giá, hoặc được nới dải.

Quyết định: áp dụng cách của mục 8 (chỉ chạy thử) cho cả ba trường hợp. Kỳ có mẫu số dưới mức tối thiểu được xử lý là "không đánh giá".

### 5.1. Giá trị tự đặt dùng để kiểm thử (Q-43, Q-44, Q-55, Q-58)

Đơn vị vận hành tự đặt các giá trị dưới đây ngày 16/12/2026 để kiểm thử được các use case bị chặn. Giá trị chờ chủ thể có thẩm quyền xác nhận (RN-11). Khi một giá trị được xác nhận khác đi, cập nhật bảng này và các đầu ra dẫn chiếu tới mã tương ứng.

| Mã | Nội dung | Giá trị tự đặt | Use case dùng |
|---|---|---|---|
| Q-43.1 | Bộ tiêu chí xếp Tier | Giữ 5 tiêu chí của Báo cáo | UC-01 |
| Q-43.2 | Thang chấm 0–3 | Ai dùng phía sau: chỉ nhóm xây bảng 0; phân tích nội bộ 1; báo cáo điều hành 2; cơ quan quản lý hoặc lãnh đạo cấp trên 3.<br>Loại dữ liệu: tạm hoặc trung gian 0; tham chiếu 1; nghiệp vụ 2; cốt lõi hoặc dữ liệu cá nhân 3.<br>Hạn có dữ liệu: không có hạn 0; trên 24 giờ 1; 6–24 giờ 2; dưới 6 giờ hoặc giờ cố định hằng ngày 3.<br>Số bảng phía sau: 0 bảng 0; 1–2 bảng 1; 3–5 bảng 2; từ 6 bảng 3.<br>Mức độ sử dụng: không có truy vấn trong 30 ngày 0; dưới 10 truy vấn/ngày 1; 10–99 truy vấn/ngày 2; từ 100 truy vấn/ngày 3 | UC-01 |
| Q-43.3 | Ngưỡng Tier | Giữ 11 / 7 / 3 của Báo cáo | UC-01 |
| Q-43.4 | Định nghĩa "dữ liệu cốt lõi", "phục vụ cơ quan quản lý" | Chưa xác định. Kiểm thử dùng cờ khai báo trên từng bảng | UC-02 |
| Q-43.5 | Ghi đè Tier | Được ghi đè; bắt buộc nêu lý do. Người được ghi đè: Chưa xác định | UC-03 |
| Q-43.6 | Người quyết định cuối khi bất đồng | Chưa xác định | — |
| Q-43.7 | Chu kỳ đánh giá lại Tier | 90 ngày; đánh giá lại ngay khi lineage thay đổi | SM-06.T3, SM-06.T4 |
| Q-43.8 | Nơi lưu điểm tiêu chí trên catalog | Chưa xác định (Q-17) | — |
| Q-44.1 | Ma trận ưu tiên | Giữ ma trận của Báo cáo | UC-40 |
| Q-44.2 | Thời hạn tiếp nhận | P1 30 phút; P2 240 phút; P3 1.440 phút; P4 không có | UC-55, SM-04.T7 |
| Q-44.3 | Thời hạn xử lý xong | P1 240 phút; P2 1.440 phút; P3 4.320 phút; P4 không có | UC-55, SM-04.T8 |
| Q-44.4 | Cách tính thời hạn | 24/7, tính từ lúc mở sự cố, không trừ ngày nghỉ | UC-55 |
| Q-44.5 | Trực P1 ngoài giờ | Có trực (hệ quả của cách tính 24/7). Danh sách trực: Chưa xác định | UC-42 |
| Q-44.6 | Chuyển cấp | Sau 30 phút kể từ khi có cờ "Quá hạn". Người nhận: Chưa xác định | UC-55, SM-04.T9 |
| Q-44.7 | Phạm vi gắn nhãn khi có P1 | Mọi sự cố P1 | UC-43 |
| Q-55.1 | Tài khoản đọc dành riêng | Chưa xác định (DBA từng nguồn) | UC-17 |
| Q-55.2 | Cơ chế giới hạn trên nguồn | Chưa xác định (DBA từng nguồn) | UC-17 |
| Q-55.3 | Thời gian chạy tối đa một truy vấn đo | 300 giây | UC-17 |
| Q-55.4 | Bộ nhớ tối đa một truy vấn đo | Chưa xác định | UC-17 |
| Q-55.5 | Số truy vấn đo đồng thời trên một nguồn | 2 | UC-17 |
| Q-55.6 | Khung giờ cấm quét | Không có | UC-17 |
| Q-55.7 | Hành vi khi vượt giới hạn | Bỏ kỳ đó và ghi lỗi thu thập | UC-17 |
| Q-55.8 | Ưu tiên khi thiếu tài nguyên | Tier 1 chạy trước; bỏ qua Tier 4 | UC-17 |
| Q-58.1 | Nền tảng chat, kênh P1/P2 | Chưa xác định | UC-42 |
| Q-58.2 | Danh sách và lịch trực | Chưa xác định | UC-42 |
| Q-58.3 | Hệ thống ticket | Chưa xác định | UC-42 |
| Q-58.4 | Giờ gửi bản tin, báo cáo tuần | Bản tin 08:00 hằng ngày; báo cáo tuần 08:00 thứ Hai. Danh sách nhận: Chưa xác định | UC-42 |
| Q-58.5 | Nguồn xác định "người dùng phía sau" | Chưa xác định | UC-42 |
| Q-58.6 | Nội dung thông báo | Tên bảng, tên cột, mã chỉ số, giá trị tổng hợp; không có giá trị dòng | UC-42 |
| Q-58.7 | Gửi lại khi thất bại | Tối đa 3 lần, mỗi chu kỳ một lần. Kênh dự phòng: Chưa xác định | UC-42 |

## 6. GHI CHÚ BIÊN TẬP CẦN KIỂM TRA

Định dạng Markdown không hỗ trợ Comment, nên các nội dung do biên tập bổ sung hoặc suy diễn được tập trung tại bảng này.

| ID | Vị trí | Loại | Nội dung cần kiểm tra | Trạng thái |
|---|---|---|---|---|
| RN-01 | Mục 3 (toàn bộ SM-01 đến SM-06) | [BỔ SUNG BIÊN TẬP] | Tên các trạng thái "Đang nạp bù lịch sử", "Hoạt động", "Đã xóa", "Điểm học hợp lệ", "Ngoài cửa sổ học", "Có nguy cơ" do biên tập đặt. Báo cáo chỉ mô tả hành vi, không đặt tên trạng thái | Chờ xác nhận |
| RN-02 | SM-01.T1, T3 | [SUY DIỄN] | Thứ tự "nạp bù lịch sử rồi mới vào SHADOW" được suy ra từ K-06 kết hợp với quy tắc "monitor mới chạy thử" | Chờ xác nhận |
| RN-03 | UC-23, dữ liệu kiểm thử | [BỔ SUNG BIÊN TẬP] | Sáu giá trị lịch sử (1,80 … 2,26%) do biên tập dựng để có đúng m = 2,03% và MAD = 0,17 như Báo cáo. Báo cáo không nêu từng giá trị | Chờ xác nhận |
| RN-04 | UC-28.O1 | [BỔ SUNG BIÊN TẬP] | Dung sai "không quá một phút" do biên tập đặt. Các ETA trong Báo cáo đã được làm tròn: 05:20, 06:10, 05:58 | Chờ xác nhận |
| RN-05 | Mục 4 (bảng nhóm F-01 đến F-14) | [BỔ SUNG BIÊN TẬP] | Cách chia nhóm chức năng do biên tập đặt, dựa trên các khối kiến trúc ở mục 7 của Báo cáo, để phục vụ ánh xạ vào mã | Chờ xác nhận |
| RN-06 | UC-39.O2, UC-53.O2 | [SUY DIỄN] | Báo cáo không nêu rõ cách đếm "2 kỳ đo" khi bất thường lặp lại mỗi kỳ (Tình huống 2) | Chờ xác nhận |
| RN-07 | UC-43.O2, O3 | [SUY DIỄN] | Báo cáo chỉ gắn hành động với P1 (bảng hành động theo ưu tiên). Việc P2–P4 không gắn nhãn, và việc chỉ gắn nhãn theo lineage, được suy ra từ bảng này | Chờ xác nhận |
| RN-08 | UC-24, dữ liệu kiểm thử | [SUY DIỄN] | Báo cáo chỉ nêu công thức thay thế khi MAD bằng 0. Tình huống "hơn một nửa số điểm bằng trung vị" là điều kiện toán học làm MAD bằng 0, do biên tập chọn | Chờ xác nhận |
| RN-09 | UC-01, UC-02, UC-12, UC-21.O5, UC-22, UC-32 (b), UC-37, UC-53 | [BỔ SUNG BIÊN TẬP] | Giá trị biên do biên tập chọn theo quy tắc của Báo cáo để kiểm thử ranh giới: tổng điểm 11/10/3/2 và 4/2; 3 yêu cầu tính lại; 33 mã tỉnh; 14 điểm cùng thứ; nhóm 0,5%; 3 cột; 7 kỳ (theo số ngày trong Tình huống 2) | Chờ xác nhận |
| RN-10 | UC-43, SM-05.T5 | [CẦN XÁC NHẬN] | Quyết định Q-57 (gắn nhãn, không chặn) khác hành động P1 "chặn dữ liệu đi tiếp xuống phía sau" trong bảng hành động theo ưu tiên của Báo cáo. UC-43.O4 (gỡ nhãn khi đóng sự cố) do biên tập bổ sung. Đề nghị xác nhận quyết định áp dụng cho mọi sự cố P1, không chỉ báo cáo sáng | Chờ xác nhận |
| RN-11 | Q-43, Q-44, Q-55, Q-58 | [CẦN XÁC NHẬN] | Giá trị do đơn vị vận hành tự đặt để kiểm thử được UC-01–UC-05, UC-17, UC-40–UC-43; chưa có phê duyệt của chủ thể có thẩm quyền. Các mục cần chỉ định chủ thể (người nhận chuyển cấp, kênh dự phòng, tài khoản DBA, nền tảng chat, danh sách trực, định nghĩa "dữ liệu cốt lõi") giữ "Chưa xác định" | Chờ xác nhận |

## PHỤ LỤC A. MA TRẬN TRUY VẾT ĐỂ ÁNH XẠ VÀO MÃ

Cột "Thành phần mã" do đơn vị phát triển điền khi ánh xạ; các dòng đã điền ghi hàm và khóa cấu hình hiện có (khóa nằm ở `dq_ew/policy.json`, mô tả tại `dq_ew/README.md` mục 4.6), phần chưa có mã ghi "chưa có mã". Kế hoạch làm phần còn thiếu: `docs/KE_HOACH_AP_DUNG_CHINH_SACH_VAN_HANH.md`. Cột "Kết quả" ghi Đạt / Không đạt / Chưa triển khai cho từng lần chạy kiểm thử.

| UC | Nhóm | Mã trong Báo cáo | Chuyển trạng thái | Thành phần mã | Kết quả |
|---|---|---|---|---|---|
| UC-01 | F-01 | Xếp Tier | SM-06.T1 | `engine.tier`, `engine.score_downstream_count`, `config_store.list_tables`; khóa `tier_thresholds`, `tier_rubric`, `tier_downstream_count_min` (POL-10) | Đạt (`test_POL10_UC01_tier_rubric_downstream_count`) |
| UC-02 | F-01 | Xếp Tier | SM-06.T1 | `engine.tier`, `config_store.list_tables`; khóa `tier_force_tier1_flags`, `tier_upstream_of_tier1_max` | Đạt |
| UC-03 | F-01 | Xếp Tier | SM-06.T2, T4 | `config_store.upsert_table`, `config_store.confirm_tier`, `config_store.list_tables`; khóa `tier_override`, `tier_review` (POL-08, POL-09) | Đạt O1, O3 (O2 chưa chặn sinh monitor trước xác nhận) |
| UC-04 | F-02 | Monitor × Tier | SM-01.T1, T2 | | |
| UC-05 | F-02 | Monitor × Tier | SM-01.T7, SM-06.T3 | | |
| UC-06 | F-02 | Ví dụ 2 | SM-01.T4 | | |
| UC-07 | F-02 | Khối phát hiện | SM-01.T5 | | |
| UC-08 | F-02 | Mục 10 | SM-01.T6, SM-02.T6 | | |
| UC-09 | F-03 | K-01 | — | | |
| UC-10 | F-03 | K-03, LW-03 | — | | |
| UC-11 | F-03 | K-02, K-03, MET-09 | — | | |
| UC-12 | F-03 | Hàng đợi tính lại | — | | |
| UC-13 | F-04 | Khối thu metric | — | | |
| UC-14 | F-04 | Khối thu metric | — | | |
| UC-15 | F-04 | K-05, MET-18, MET-28, MET-31 | — | | |
| UC-16 | F-04 | K-06 | SM-01.T1, T3 | | |
| UC-17 | F-04 | Mục 10 | — | `db_adapters.run_with_source_limits`, `BaseAdapter.statement_timeout_sql`, `collect_s2.py`, `collect_local.collect_tables_with_limits` (chưa nối vào luồng thu lab `collect_all_for_day`); khóa `source_limits` (POL-07) | Đạt O2–O5 ở mức hàm (`test_POL07_UC17_source_limits`, `test_POL07_collect_local_parallel_and_atomic_timeout`); O1 chờ Q-55.2, Q-55.4 |
| UC-18 | F-05 | Lưu theo khóa | SM-02.T1–T3 | | |
| UC-19 | F-05 | Cờ loại trừ | SM-02.T4–T6 | | |
| UC-20 | F-05 | Settle window | SM-02.T1, T3 | | |
| UC-21 | F-06 | DQ-03, SC-01, GV-02, VN-*, OP-05 | SM-03 | | |
| UC-22 | F-07 | LW-01, MET-01 | SM-03 | | |
| UC-23 | F-07 | LW-06, MET-10 | SM-03 | | |
| UC-24 | F-07 | Quy tắc chung Bảng 3 | SM-03 | | |
| UC-25 | F-07 | Quy tắc chung Bảng 3 | SM-03.T4 | | |
| UC-26 | F-07 | LW-02, MET-04 | SM-03 | | |
| UC-27 | F-07 | LW-03, MET-05 đến MET-07 | SM-03 | | |
| UC-28 | F-07 | LW-04 | SM-05.T1–T6 | | |
| UC-29 | F-07 | LW-05, MET-19 | SM-03 | | |
| UC-30 | F-07 | LW-07 | SM-03 | | |
| UC-31 | F-07 | LW-08, MET-12, MET-17 | SM-03 | | |
| UC-32 | F-07 | LW-09, MET-13 | SM-03 | | |
| UC-33 | F-07 | LW-10, MET-18 | SM-03 | | |
| UC-34 | F-07 | LW-11, MET-22 | SM-03 | | |
| UC-35 | F-07 | Khối phát hiện | — | | |
| UC-36 | F-08 | Từ điểm bất thường đến sự cố | SM-04.T1 | | |
| UC-37 | F-08 | Gom cảnh báo | SM-04.T1 | | |
| UC-38 | F-08 | Hình 4 | SM-04.T2 | | |
| UC-39 | F-08 | Quy tắc 2 kỳ đo | SM-04.T3 | | |
| UC-40 | F-08 | Ma trận ưu tiên | — | `engine._handle`; khóa `priority`, `severity_order`, `big_deviation_factor` | Đạt |
| UC-41 | F-08 | Bốn trạng thái | SM-04.T4–T6 | `engine.ack`, `engine.assign`, `engine.close`; `engine.CLOSE_REASONS` | Đạt |
| UC-55 | F-08 | Mức ưu tiên và xử lý sự cố | SM-04.T7–T9 | `engine.refresh_incident_flags`; khóa `ack_sla_minutes`, `resolve_sla_minutes`, `sla_calendar`, `escalation` (POL-06; `to=null` chỉ đánh dấu theo Q-44.6) | Đạt |
| UC-42 | F-09 | Hành động theo ưu tiên | — | `engine.resolve_notification_recipients`, `engine.sanitize_notification_*`, `scheduler.dispatch_outbox`, `scheduler.run_scheduled_digests`, `datamind_deploy/notifiers.py`, `cfg_channels`; khóa `channels`, `notify_retry`, `notify_schedule`, `notify_content`, `notify_recipients_by_tier` (POL-02..POL-05) | Đạt O1, O3–O7 (O2 downstream_owner chờ Q-58.5; O5/O6 danh sách nhận & kênh dự phòng chờ Q-58.4/7) |
| UC-43 | F-09 | Gắn nhãn khi có P1 | SM-05.T5 | `notifiers.get_downstream_label_status`, `scheduler.run_gate`, `web_app._get_downstream_label`; khóa `p1_label_downstream`, `channels.P1` (POL-01 / Q-57) | Đạt |
| UC-44 | F-10 | Nhãn phản hồi | SM-02.T5, T6 | | |
| UC-45 | F-10 | Lịch nghiệp vụ | SM-02.T4 | | |
| UC-46 | F-11 | Phân loại cảnh báo | — | | |
| UC-47 | F-11 | Bất thường nhiều chiều | — | | |
| UC-48 | F-11 | Chạy thử song song | — | | |
| UC-49 | F-12 | Lớp tích hợp catalog | SM-01.T1, T2, T8 | | |
| UC-50 | F-13 | Hình 6 | — | | |
| UC-51 | F-13 | Hình 7 | — | | |
| UC-52 | F-14 | Tình huống 1, Ví dụ 1 | SM-05 | | |
| UC-53 | F-14 | Tình huống 2 | SM-04.T1, T3 | | |
| UC-54 | F-14 | Mục 9 | SM-04, SM-01.T6 | | |
