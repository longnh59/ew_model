"""SP-10: Runtime Qualification & Model Calibration Suite (benchmarks/runtime_qualification_v3).

Giữ nguyên toàn bộ benchmark đã đóng băng (early_warning*, enterprise_dq_v1, enterprise_validation_v2).
Tách bạch rõ 4 mô-đun kiểm định:
- priority_calibration.py (Agent 2 / F-85): Confusion matrix P1/P2/P3/NONE & tách 5 chỉ số ưu tiên.
- runtime_parity.py (Agent 3 / F-86 & F-87): Đối chiếu A (SP-09 adapter) vs B (dq_ew.Engine thực) vs C (Scheduler->Engine->Incident->Outbox thực) + workload monitor-day thật.
- recovery_qualification.py (Agent 4 / F-88): Phân tích 29/60 ca lỗi SP-09 & kiểm định máy trạng thái phục hồi 7 trạng thái.
- eta_qualification.py (Agent 5): Phân tách stall classification vs regression ETA trên 9 chế độ batch x 6 mốc phút (15..180m) x 30 seed.
"""
