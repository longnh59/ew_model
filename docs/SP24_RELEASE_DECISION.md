# SP-24. Quyết định phát hành

Tài liệu trình Chief Architect xem xét kết quả SP-24 và điều kiện để đưa bản này lên DEV, sau đó vào nhánh chính.

## 1. Kết luận

| Nội dung | Trạng thái |
|---|---|
| Nâng bản trên DEV để chạy nghiệm thu | Đề nghị thực hiện, sau khi sao lưu và kiểm khôi phục đạt |
| Nghiệm thu tích hợp trên DEV | Chưa đạt: phần lớn kịch bản đang BLOCKED |
| Hợp nhất vào nhánh chính | Chưa đủ điều kiện |
| Người phê duyệt | Chief Architect. Chờ phê duyệt |

## 2. Căn cứ

- Trên DEV, bản `20cb4af`: bốn trong sáu tài khoản sai vai trò, `manager.biz` thừa quyền, bảng không có miền.
- Lỗi SP24-F11 làm mọi lượt thực thi phương án ở chế độ production bị chặn. Bản đang chạy trên DEV có lỗi này theo mã nguồn; chưa chạy lại trên DEV.
- Bản sửa đã qua test tự động và lượt chạy đầu cuối trên môi trường thử cục bộ. OpenMetadata của môi trường này là giả lập nên không thay cho nghiệm thu DEV.
- Còn hai bước không đạt đã biết: Data Steward xác minh phục hồi (Q-73) và đóng sự cố dữ liệu đến muộn (Q-75).

Chi tiết: [kết quả và lỗi](SP24_KIEM_THU_TICH_HOP_DEV.md), [vai trò](SP24_ROLE_MATRIX.md), [bằng chứng](SP24_E2E_EVIDENCE.md), [trải nghiệm](SP24_UX_FINDINGS.md).

## 3. Quyết định cần có

| Mã | Nội dung | Phần đang chờ |
|---|---|---|
| Q-70 | Khung giờ dừng OpenMetadata trên DEV | Kiểm hết hạn đồng bộ và tự phục hồi |
| Q-71 | Kết nối AI thật, cấu hình trong giao diện EW bằng tài khoản `de.bank` | Kịch bản AI |
| Q-72 | Cho phép tạo và ghi schema `ew_qa_sp24` trên PostgreSQL DEV | Luồng đầu cuối, mười tình huống dữ liệu |
| Q-73 | Quyền xác minh phục hồi của Data Steward | E2E-14 |
| Q-74 | Cách xử lý mặc định khi kỳ không có dòng nào | Quy tắc mặc định của giám sát |
| Q-75 | Mốc xác minh phục hồi của dữ liệu đến muộn | DATA-05 |

## 4. Nâng bản trên DEV

Bản này chuyển mã bảng của giám sát, sự cố và phương án sang dạng mới. Việc chuyển không có bước đảo ngược, nên phải sao lưu và kiểm khôi phục trước khi chạy bản mới.

`deploy/demo_multi_storage/sp24_upgrade.sh` thực hiện theo thứ tự: dựng ảnh mới, dừng ứng dụng, sao lưu PostgreSQL, khôi phục thử vào CSDL tạm và so số dòng từng bảng, rồi mới chạy bản mới. Sao lưu hoặc khôi phục thử không đạt thì tập lệnh chạy lại bản cũ và dừng. Tập lệnh dừng ngay từ đầu nếu mã trên máy chủ có sửa đổi chưa commit, và không xóa volume. Tập lệnh đã được kiểm cú pháp và kiểm phần sao lưu, khôi phục với PostgreSQL 16; chưa chạy trọn vẹn với Docker.

EW không phục vụ từ lúc sao lưu đến khi bản mới sẵn sàng. Thời lượng chưa xác định vì phụ thuộc kích thước CSDL.

Ảnh cũ trên DEV có thể chứa tệp mật khẩu của sáu tài khoản kiểm thử (SP24-F16). Kiểm bằng lệnh sau; lệnh chỉ báo có hay không, không in nội dung. Nếu có, đổi mật khẩu sáu tài khoản và xóa ảnh cũ khi không còn cần để quay lại.

```bash
docker run --rm --entrypoint sh ew-model-dev-multidb:local -c 'test -e /opt/ew_model/deploy/demo_multi_storage/.demo_accounts.txt && echo CO || echo KHONG'
```

## 5. Quay lại bản cũ

Dùng khi bản mới đã khởi động và có lỗi. Dữ liệu EW phát sinh sau thời điểm sao lưu sẽ mất. Tập lệnh nâng bản in ra tên ảnh cũ và đường dẫn bản sao lưu ở dòng cuối; thay hai giá trị đó vào hai biến đầu tiên.

```bash
cd /opt/ew_model/deploy/docker
OLD="<ảnh cũ>"
F="<đường dẫn bản sao lưu>"
D=../demo_multi_storage
dc() { docker compose --env-file .env --env-file "$D/.env.demo" -f compose.dev.yml -f compose.override.yml -f "$D/compose.ew-multidb.yml" "$@"; }
(cd "$(dirname "$F")" && sha256sum -c "$(basename "$F").sha256") &&
docker tag "$OLD" ew-model-dev-multidb:local &&
dc stop web scheduler outbox &&
dc exec -T postgres pg_restore -U ewdev -d ewdev --clean --if-exists --no-owner --single-transaction < "$F" &&
dc up -d --force-recreate --no-deps --wait web scheduler outbox
```

Khôi phục chạy trong một giao dịch: lỗi giữa chừng thì CSDL giữ nguyên trạng thái trước đó và ứng dụng chưa được chạy lại.

## 6. Kế hoạch dừng OpenMetadata

Chờ xác nhận khung giờ (Q-70). Chỉ dừng container `openmetadata_server`. Không dừng PostgreSQL, Elasticsearch, Airflow và không xóa volume.

| Bước | Thao tác | Kỳ vọng |
|---|---|---|
| 1 | Kiểm không có tác vụ thu thập metadata đang chạy trong Airflow | Không có tác vụ dở dang |
| 2 | Chạy `bash sp24.sh watch` ở cửa sổ thứ hai | Ghi trạng thái ban đầu |
| 3 | `docker stop openmetadata_server` | Giao diện OpenMetadata ngừng phục vụ |
| 4 | Chờ quá 300 giây kể từ lần đồng bộ cuối | EW báo dữ liệu tổ chức hết hạn, chặn thao tác cần quyền |
| 5 | `docker start openmetadata_server` | OpenMetadata sẵn sàng trở lại |
| 6 | Chờ một chu kỳ làm mới của EW, khoảng 100 giây | EW tự phục hồi, không cần khởi động lại |

Phần chịu ảnh hưởng: giao diện và API OpenMetadata, tác vụ thu thập metadata của Airflow, đăng nhập mới vào EW. Thời lượng dự kiến 10 đến 15 phút, gồm 300 giây chờ hết hạn, thời gian khởi động OpenMetadata và một chu kỳ làm mới.

Dừng thử nghiệm và chạy lại `openmetadata_server` ngay nếu có người dùng khác cần OpenMetadata trong khung giờ này.

## 7. Điều kiện hợp nhất

1. Các kịch bản không phụ thuộc AI đạt trên DEV với mã commit của bản được đề nghị hợp nhất.
2. Q-73, Q-74, Q-75 có quyết định, hoặc được chấp nhận là hạn chế đã biết.
3. Kịch bản AI đạt, hoặc phạm vi phát hành loại trừ AI.
4. Chief Architect phê duyệt.
