# SP-12B — Hợp nhất runtime đo thực tế và Personal AI

**Quyết định:** PASS hồi quy offline; **REWORK trước khi nghiệm thu tích hợp DEV hoặc PROD**. Không nhầm lẫn contract test với kết nối hạ tầng thực.

## 1. Git và phạm vi

Nhánh `feat/sp12b-unified-authentic-runtime`. Merge commit cdf049085a574e6e74389bbc02ab575f86310756 có hai parent 3109791923ce7e66435aa186862d6362722e8255 (SP-12), 36908ec6621185f56d995322c6d809d91f961c13 (SP-12A). GitHub compare xác nhận cả hai là ancestor. Không merge main, không force-push. Không dùng API key bên ngoài hoặc gọi provider thật.

## 2. Kiểm chứng thay đổi

| Phát hiện | Sửa và bằng chứng mã | Kết luận |
|---|---|---|
| F-96/97/99: checkpoint và ETA | `datamind_deploy/sp12_dq_collectors.py:476,867-904` ORDER BY DESC, trùng timestamp hoặc thiếu expected_total/tốc độ khi đang chạy trả INSUFFICIENT_DATA; batch hoàn thành dùng elapsed. | SQLite thật, checkpoint 501 dòng |
| F-98: segment | `sp12_dq_collectors.py:951-957` thiếu expected_segments trả INSUFFICIENT_DATA. Không suy ra mặc định từ phần dữ liệu đã thấy. | SQLite thật |
| F-100: xác minh LLM | `sp12a_personal_ai_service.py:656-687` yêu cầu đúng nonce động và tổng số nguyên, đúng cấu trúc JSON. Phản hồi cố định, nonce sai, tổng sai, thiếu trường không đạt xác minh. | Mock/loopback contract, LIVE_INFERENCE_UNVERIFIED |
| F-101: hội thoại | `sp12a_personal_ai_service.py:940,1032,1072` bind owner, incident, asset, domain; quét lại lịch sử trước gửi; chặn dùng ID hội thoại sự cố khác. | Contract + SQLite |
| F-102: baseline thật | `sp07_config_and_scheduler.py:1378-1423` dùng kết quả scheduler kỳ trước của cùng fingerprint nguồn/rule, loại WARN/FAIL, incident và settle. Cold-start với <10 điểm, báo INSUFFICIENT_DATA, không tạo incident. `om_spm05_service.py:1605` dùng snapshot cho remeasure. | SQLite theo ngày, seed độc lập, rerun không tự đưa chính kỳ vào baseline |
| F-103: chọn kết nối rõ ràng | `om_spm05_service.py:1825-1918` API legacy chỉ gọi gateway tổ chức khi chọn explicit organization_gateway, còn chưa cấu hình trả AI_NOT_CONFIGURED. UI Personal AI không có fallback giả. | Contract. Chọn gateway tổ chức trên UI mới còn thiếu |
| F-104: tính lại độc lập | `test_sp12b_authentic_runtime.py:85` sinh table, monitor, số dòng, số NULL, vị trí NULL và ngày động; so sánh tỷ lệ với k/n; kiểm tra phân loại và incident sau đủ lịch sử. Seed tái lập được. | SQLite thật |
| Grid dữ liệu giả | `om_spm05_service.py:1083,1170` thay modulo status/sparkline tự sinh bằng số đo và trạng thái scheduler thực tế. Không có kỳ đo => NOT_EVALUATED, observed_value=null; nhiều monitor không trộn chart. | Test động và UI API |
| Gợi ý SQL thiếu nguồn/kỳ | `sp12a_personal_ai_service.py:846` bỏ ngày cứng; thiếu nguồn hoặc kỳ không sinh SQL hint, khai báo thiếu thông tin. | Regression |
| Chat UX | `static/spm05/components.css:680` vùng lịch sử có overflow-y auto và overscroll containment; `ai_advisor_view.js:130,232-251,293` theo dõi scroll độc lập, giữ vị trí khi đọc cũ, tới cuối, hủy stream khi đổi kết nối; hiển thị baseline/provenance. | Node syntax check; chưa có browser evidence |
| Personal LLM | `sp12a_llm_vault_and_providers.py:437-718` registry 15 lựa chọn, 11 SUPPORTED và 4 PLANNED_EXTENSION. CRUD theo user, vault AES-GCM, tách user/admin, rotate/revoke key. | Hồi quy hợp nhất giữ các chức năng SP-12A; test provider wire protocol là mô phỏng |

## 3. Kiểm thử thực tế

Python 3.12.16, cờ -W default, các nhóm theo CI.

| Bộ | Pass | Fail | Error | Thời gian |
|---|---:|---:|---:|---:|
| dq_ew | 82 | 0 | 0 | 60.818s |
| live_lab | 63 | 0 | 0 | 8.845s |
| datamind_deploy (sau toàn bộ sửa) | 167 | 0 | 0 | 34.165s |
| benchmarks (sau chuyển fixture sang baseline thật) | 48 | 0 | 0 | 176.227s |
| Tổng | 360 | 0 | 0 | |
| Parity F86/F87 kiểm tra lại sau thay grid và snapshot | 1 | 0 | 0 | 1.945s |
| 30 seed động với variant kiểm thử baseline trước mở rộng kiểm tra grid/rerun | 30 | 0 | 0 | 31.272s |

Không xuất hiện Python Warning trong bốn log tổng hợp. Có thông báo ứng dụng DQ_PII_SALT chưa đặt, dùng muối tạm trong lab, cần secret ổn định trước DEV. Ma trận 16 DQ x 6 trạng thái, lifecycle, retry, escalation, recovery và ba luồng parity nằm trong suite trên. Sau bỏ baseline giả, lượt Datamind đầu có 16 fail + 2 error trên 167 test, benchmark 1 fail trên 48. Nguyên nhân chính là các fixture cũ không thu đủ dữ liệu train. Chuyển các fixture sang warm_history qua SQLite và scheduler trước khi đánh giá, giữ các assertion nghiệp vụ; cập nhật assertion grid và gateway theo hợp đồng mới. Hồi quy sau đó đạt kết quả trên.

Tái lập seed: tại datamind_deploy, chạy `SP12B_QA_SEED=<seed> python -W default -m unittest test_sp12b_authentic_runtime.TestSP12BAuthenticity.test_dynamic_real_baseline -v`. Danh sách 30 seed trong SP12B_RANDOM_SEEDS.json, các lượt mở rộng sau đó cũng PASS với seed 2616837998 và 1175582645. Dữ liệu test sinh động vẫn là dữ liệu kiểm thử, không phải dữ liệu sản xuất.

## 4. Rủi ro và điều kiện release còn mở

| ID | Mức | Vị trí và điều kiện tái hiện | Hành động |
|---|---|---|---|
| R1 | Cao | `sp07_config_and_scheduler.py:1603-1605` rule_spec active_upstream_incidents_override có thể thay số sự cố upstream đo thực bằng giá trị nhập, chưa có guard PROD tại nhánh này. | Cấm override trong PROD hoặc tách thành simulation có provenance, test cấu hình bất hợp lệ |
| R2 | Cao | `sp07_config_and_scheduler.py:1401-1423` fetchall lịch sử monitor trước kỳ hiện tại, không có giới hạn query; lịch sử dài/rerun nhiều sẽ tăng thời gian/RAM. | Index, lịch sử chuẩn theo kỳ/version, bounded query và scale test |
| R3 | Trung bình | `om_spm05_service.py:1170` grid join monitor hiện tại; nếu thay cấu hình monitor thì cần phân biệt kết quả lịch sử theo phiên bản. | Persist identity/version mỗi observation, thêm test thay nguồn/cấu hình, backfill |
| R4 | Trung bình | `sp12_dq_collectors.py:1137-1182` còn rule_defaults; chưa kiểm chứng mapping từng ngưỡng tới chính sách Q-xx đã duyệt. | Không đồng nhất default kỹ thuật với quyết định nghiệp vụ, quản lý qua policy có version; thiếu tiêu chí bắt buộc => insufficient |
| R5 | Cao | `om_spm05_service.py:1867` gateway tổ chức legacy có chọn explicit nhưng UI hiện dùng danh sách personal. | Hoàn thiện selection và policy phân quyền, tách vault người dùng khỏi secret hạ tầng |
| R6 | Cao | `static/spm05/ai_advisor_view.js`, `sp12a_llm_vault_and_providers.py`: không chạy browser mới vì thiếu binary /usr/lib/chromium/chromium; contract provider không chứng minh inference thật. | Test desktop/laptop, stream/cancel, pin/scroll; live provider với key do người dùng cấp trong UI, không đưa key vào mã/log |
| R7 | Cao | Chưa đo trên OpenMetadata DEV, PostgreSQL production, CSDL ngoài SQLite thực, chưa kiểm chứng IAM/SSO, secret lifecycle, deployment và phục hồi ở hạ tầng đích. | Stage tích hợp DEV tách riêng, bảo toàn chế độ chỉ đọc/PII/HITL; thu evidence theo connector thực tế |

Không tự phê duyệt pilot/production; không chứng thực đầy đủ mọi rule và mọi Q-xx. 360 test là bằng chứng hồi quy tại workspace, không phải giấy nghiệm thu hạ tầng. GitHub Actions là một cổng riêng cần xác nhận.
