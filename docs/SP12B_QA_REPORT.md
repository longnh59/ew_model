# SP-12B — Bàn giao giữa sprint (REWORK)

## Git

Hai nhánh gốc SP-12 3109791923ce7e66435aa186862d6362722e8255 và SP-12A 36908ec6621185f56d995322c6d809d91f961c13 được hợp nhất bằng merge commit cdf049085a574e6e74389bbc02ab575f86310756. Kiểm tra compare GitHub xác nhận cả hai đều là ancestor. Không merge main. Không force-push. Không chạy API LLM ngoài môi trường.

## Thay đổi

- F-96/97/99: truy vấn checkpoint mới nhất DESC; thiếu expected_total hoặc tốc độ, thời gian không hợp lệ trả INSUFFICIENT_DATA; batch hoàn thành dùng elapsed; checkpoint cùng timestamp fail-closed.
- F-98: thiếu expected_segments trả INSUFFICIENT_DATA.
- F-100: thử thách nonce và phép cộng kiểm tra JSON nghiêm ngặt trước khi đánh dấu xác minh. Mock không chứng minh LLM thật.
- F-101: hội thoại gắn owner, incident, FQN và domain; truy cập khác sự cố bị chặn; quét lại lịch sử trước khi gửi.
- F-102: bỏ lịch sử MAD giả. Dùng kết quả thu từ scheduler-run cho cùng monitor và fingerprint cấu hình/nguồn, kỳ trước, loại trừ WARN/FAIL, không lấy run settle. Cold-start báo chưa đủ dữ liệu, không tạo incident. Bỏ dữ liệu chart tự sinh.
- F-103: chỉ gọi gateway tổ chức cũ khi explicit connection_id=organization_gateway ở API legacy; bỏ nhãn fallback trong cấu hình. Chưa hoàn thiện lựa chọn gateway tổ chức trên UI mới.
- F-104: thêm kiểm thử động với số lượng dòng, số NULL, ngày và vị trí NULL; kiểm tra tỷ lệ bằng công thức độc lập. Test hồi quy cũ vẫn được giữ.

## Kiểm thử thực tế tại Python 3.12.16

| Nhóm | Pass | Fail | Error | Thời gian |
|---|---:|---:|---:|---:|
| Datamind baseline sau hợp nhất | 164 | 0 | 0 | 27.026s |
| dq_ew | 82 | 0 | 0 | 60.818s |
| live_lab | 63 | 0 | 0 | 8.845s |
| datamind_deploy sau sửa (trước khi siết định dạng JSON challenge) | 149 | 16 | 2 | 29.251s |
| benchmarks | 47 | 1 | 0 | 188.775s |
| AI + test SP12B + SP06 sau siết JSON challenge | 12 | 0 | 0 | 13.785s |
| 30 seed động độc lập | 30 | 0 | 0 | 31.272s |

Không có Python Warning trong các log. Có thông báo DQ_PII_SALT chưa đặt trong lab. 30 seed lưu ở SP12B_RANDOM_SEEDS.json. Không kiểm chứng provider cloud/self-hosted thật, OpenMetadata DEV/PROD, các dialect ngoài SQLite hoặc UI browser mới. Những dữ liệu này chưa được công nhận LIVE_VERIFIED.

## Release blockers

Không sửa assertion cũ để che việc thiếu baseline. Các test cũ dưới đây phải thiết lập lịch sử qua nguồn và scheduler trước khi kiểm tra WARN/FAIL, rồi chạy lại đầy đủ. Benchmark F86/F87 parity B/C 4/8 thay vì 8/8 phải phân tích lại. Không tuyên bố các lỗi đã đóng hoàn toàn. Cần bổ sung kiểm thử nguồn/config thay đổi, backfill nhiều kỳ, remeasure bất biến, concurrency, giới hạn lưu trữ lịch sử, exclusion policy và UI. Chưa hoàn thành audit toàn runtime, còn giá trị default rule, lineage override, provenance của dữ liệu demo, chính sách Q-xx và đường chạy legacy cần phân loại. Cơ chế baseline hiện truy vấn lịch sử chạy scheduler nên cần kiểm chứng hiệu năng khi scale. Không tự phê duyệt triển khai.

### Datamind chưa đạt
- ERROR: test_02_16_dq_dimensions_honest_runtime_parity (test_sp11_e2e_and_16dq_parity.TestSP11E2EAnd16DQParity.test_02_16_dq_dimensions_honest_runtime_parity)
- ERROR: test_03_full_e2e_lifecycle_source_to_manual_close_and_restart_persistence (test_sp11_e2e_and_16dq_parity.TestSP11E2EAnd16DQParity.test_03_full_e2e_lifecycle_source_to_manual_close_and_restart_persistence)
- FAIL: test_01_full_14_step_e2e_closed_loop_with_real_sqlite_mutation_and_restart_audit (test_sp07_integrated_ops.TestSP07IntegratedOperations.test_01_full_14_step_e2e_closed_loop_with_real_sqlite_mutation_and_restart_audit)
- FAIL: test_02_all_eight_mandatory_failure_and_edge_cases (test_sp07_integrated_ops.TestSP07IntegratedOperations.test_02_all_eight_mandatory_failure_and_edge_cases)
- FAIL: test_f75_no_fixed_2026_12_20_date_advances_across_business_days (test_sp08_findings_repro.TestSP08FindingsF75ToF80.test_f75_no_fixed_2026_12_20_date_advances_across_business_days)
- FAIL: test_f76_source_unavailable_does_not_permanently_block_recovery_evaluation (test_sp08_findings_repro.TestSP08FindingsF75ToF80.test_f76_source_unavailable_does_not_permanently_block_recovery_evaluation)
- FAIL: test_01_to_04_32_day_continuous_month_year_boundary_late_batch_and_settle_window (test_sp08_continuous_runtime.TestSP08ContinuousRuntime20Scenarios.test_01_to_04_32_day_continuous_month_year_boundary_late_batch_and_settle_window)
- FAIL: test_05_to_13_reliability_multiworker_crash_restart_live_config_maintenance_backfill (test_sp08_continuous_runtime.TestSP08ContinuousRuntime20Scenarios.test_05_to_13_reliability_multiworker_crash_restart_live_config_maintenance_backfill)
- FAIL: test_14_to_20_owner_leave_sla_escalation_notif_recovery_no_dup_downstream_and_prod_guards (test_sp08_continuous_runtime.TestSP08ContinuousRuntime20Scenarios.test_14_to_20_owner_leave_sla_escalation_notif_recovery_no_dup_downstream_and_prod_guards)
- FAIL: test_f82_max_retries_3_caps_collector_at_4_calls_and_transitions_retry_exhausted (test_sp09_findings_repro.TestSP09FindingsF81ToF83.test_f82_max_retries_3_caps_collector_at_4_calls_and_transitions_retry_exhausted)
- FAIL: test_f83_expired_lease_fails_verify_fencing_token_and_blocks_atomic_late_write (test_sp09_findings_repro.TestSP09FindingsF81ToF83.test_f83_expired_lease_fails_verify_fencing_token_and_blocks_atomic_late_write)
- FAIL: test_01_f84_crash_between_alert_commit_and_incident_never_loses_incident_on_restart (test_sp10_findings_f84_f88.TestSP10TransactionalIntegrityAndConcurrency.test_01_f84_crash_between_alert_commit_and_incident_never_loses_incident_on_restart)
- FAIL: test_02_f84_crash_at_outbox_boundary_and_mid_commit_reconciles_without_duplicates (test_sp10_findings_f84_f88.TestSP10TransactionalIntegrityAndConcurrency.test_02_f84_crash_at_outbox_boundary_and_mid_commit_reconciles_without_duplicates)
- FAIL: test_01_f89_delivery_status_http503_dryrun_multibatch_fallback_timeout_reconcile (test_sp11_findings_f89_f91.TestSP11FindingsF89F91.test_01_f89_delivery_status_http503_dryrun_multibatch_fallback_timeout_reconcile)
- FAIL: test_02_f90_priority_escalation_p3_to_p1_p3_to_p2_p2_to_p1_repeat_and_no_auto_downgrade (test_sp11_findings_f89_f91.TestSP11FindingsF89F91.test_02_f90_priority_escalation_p3_to_p1_p3_to_p2_p2_to_p1_repeat_and_no_auto_downgrade)
- FAIL: test_03_f91_fail_closed_recovery_verifier_and_runtime_integration (test_sp11_findings_f89_f91.TestSP11FindingsF89F91.test_03_f91_fail_closed_recovery_verifier_and_runtime_integration)
- FAIL: test_04_crash_and_restart_after_escalation_before_outbox_and_deploy_kit_presence (test_sp11_e2e_and_16dq_parity.TestSP11E2EAnd16DQParity.test_04_crash_and_restart_after_escalation_before_outbox_and_deploy_kit_presence)
- FAIL: test_01_all_16_dq_dimensions_x_6_states_full_live_e2e (test_sp12_16dq_e2e_matrix.TestSP12SixteenDQFullE2EMatrix.test_01_all_16_dq_dimensions_x_6_states_full_live_e2e)
