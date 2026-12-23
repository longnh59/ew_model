# SP-11 — Quyết Định Phát Hành & Cổng Thẩm Định Độc Lập (`REVIEW`)

> **Nhánh bàn giao:** `feat/sp11-om-server-readiness`  
> **Base commit:** `0a83aa0619b60e299a618177b4d87d2fd0321623` (`feat/sp10-runtime-model-qualification`)  
> **Trạng thái hiện tại:** **`REVIEW` — Dừng để ChatGPT thẩm định độc lập (KHÔNG merge `main`, KHÔNG kết nối DEV/PROD thật)**

---

## 1. Phán quyết sẵn sàng trung thực theo từng môi trường

| Giai đoạn / Môi trường | Phán quyết SP-11 | Cơ sở & Điều kiện bắt buộc |
|---|---|---|
| **Offline Engineering & Independent Audit** | **PASS (READY FOR REVIEW)** | `338/338` test PASS (`-W default`, `0` warning); `F-89`, `F-90`, `F-91` đã tái hiện FAIL trước sửa -> PASS sau sửa; `sp11_om_preflight.py`, PostgreSQL 16 opt-in suite, Linux `deploy/` kit, Setup Wizard 10 bước & E2E lifecycle hoàn chỉnh; 0 sửa đổi thư mục đóng băng |
| **Cài đặt máy chủ DEV (Chế độ SHADOW)** | **READY TO EXECUTE ONCE DEV INPUTS PROVIDED** | Bộ cài `deploy/` (Docker Compose + systemd), `preflight.sh`, `sp11_om_preflight.py`, `test_sp11_pg16_integration.py` và `docs/SP11_DEV_INFRA_CHECKLIST.md` đã sẵn sàng. Chủ dự án chỉ cần cung cấp đầu vào DEV để đóng `UNVERIFIED_ON_LIVE_PG` và `UNVERIFIED_ON_LIVE_OM` |
| **Vận hành Pilot ACTIVE / Production** | **BLOCKED BY LIVE VERIFICATION & GOVERNANCE** | Bắt buộc: (1) PASS `test_sp11_pg16_integration.py` trên **PostgreSQL 16 thật**, (2) PASS `sp11_om_preflight.py --live-probe` trên **OpenMetadata DEV thật**, (3) kiểm chứng read-only các dialect Pilot, (4) phê duyệt chính thức **`Q-26`, `Q-58`, `Q-59`**, **F-85 priority policy**, và **F-88/F-91 TTL** |

---

## 2. Các hạng mục giữ nguyên trạng thái mở / chưa kiểm chứng (Công khai trung thực)
1. **`UNVERIFIED_ON_LIVE_PG`:** Đường chạy PostgreSQL 16 (`001..004_up.sql`, transaction, CAS lease, outbox) đã rà soát tĩnh và có bộ opt-in `EW_PG16_TEST_DSN`, nhưng **chưa chạy trên PostgreSQL 16 thật**.
2. **`UNVERIFIED_ON_LIVE_OM`:** `sp11_om_preflight.py` đã xác minh bằng dry-run và loopback HTTP mock (`127.0.0.1`), **chưa kết nối OpenMetadata DEV thật**.
3. **8/16 nhóm DQ ở trạng thái `NOT_CONNECTED` trong runtime scheduler:** `DQ-05`, `DQ-06`, `DQ-07`, `DQ-08`, `DQ-09`, `DQ-13`, `DQ-15`, `DQ-16` (đã công khai chi tiết trong `docs/SP11_E2E_TEST_REPORT.md`).
4. **Quyết định nghiệp vụ chưa chốt (không tự quyết trong SP-11):** `Q-26`, `Q-58`, `Q-59`, chính sách ưu tiên `F-85`, và `TTL` bằng chứng đo lại `F-88/F-91`.

---

## 3. Lệnh tái lập nhanh cho Thẩm định viên độc lập

```bash
# 1. Xác minh toàn bộ test SP-11 (F-89..F-91, OM Preflight, PG16 Readiness, Setup Wizard 10 bước, 16-DQ Parity, E2E)
python -W default -m unittest \
  datamind_deploy/test_sp11_findings_f89_f91.py \
  datamind_deploy/test_sp11_om_preflight.py \
  datamind_deploy/test_sp11_pg16_integration.py \
  datamind_deploy/test_sp11_e2e_and_16dq_parity.py -v

# 2. Chạy trình OpenMetadata Preflight ở chế độ dry-run (0 network calls)
python datamind_deploy/sp11_om_preflight.py --om-base-url http://127.0.0.1:8585 --expected-version 1.5.4

# 3. Chạy kiểm tra Linux deploy scripts ở chế độ dry-run an toàn
bash deploy/scripts/preflight.sh --dry-run
bash deploy/scripts/install.sh --mode=docker --dry-run

# 4. Chạy toàn bộ 338 test hồi quy CI
python -W default -m unittest discover -s dq_ew -p "test*.py"
python -W default -m unittest discover -s live_lab -p "test*.py"
python -W default -m unittest discover -s datamind_deploy -p "test*.py"
python -W default -m unittest \
  benchmarks.early_warning.test_benchmark \
  benchmarks.early_warning_v2.test_benchmark \
  benchmarks.early_warning_v2_1.test_benchmark \
  benchmarks.early_warning_v2_2.test_benchmark \
  benchmarks.early_warning_v2_3.test_benchmark \
  benchmarks.enterprise_dq_v1.test_benchmark \
  benchmarks.enterprise_validation_v2.test_benchmark \
  benchmarks.runtime_qualification_v3.test_benchmark
```

---

## 4. Danh mục tài liệu bàn giao SP-11 (10 tệp)
1. `docs/SP11_FINDINGS_F89_F91.md`
2. `docs/SP11_OPENMETADATA_SETUP.md`
3. `docs/SP11_POSTGRESQL_SETUP.md`
4. `docs/SP11_SERVER_INSTALLATION.md`
5. `docs/SP11_CONFIGURATION_WIZARD.md`
6. `docs/SP11_OPERATIONS_RUNBOOK.md`
7. `docs/SP11_DISASTER_RECOVERY.md`
8. `docs/SP11_E2E_TEST_REPORT.md`
9. `docs/SP11_RELEASE_DECISION.md`
10. `docs/SP11_DEV_INFRA_CHECKLIST.md`
