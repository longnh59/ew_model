"""SP-09: Enterprise Data Quality Model Validation & Simulation Suite (v2).

Tách bạch hoàn toàn các thành phần để chống data leakage và circular validation:
- topology.py: Mô phỏng doanh nghiệp 5 domain, 55 bảng có DAG lineage, 365 ngày lịch sử metric.
- scenarios.py: Danh mục 108 kịch bản bao phủ đủ 16 nhóm DQ (DQ-01..DQ-16) + 15 kịch bản bắt buộc + holdout_novel.
- injector.py: Tiêm lỗi & tách sạch đầu vào quan sát (strip_ground_truth_for_detector) không lọt nhãn.
- engine_adapter.py: Chạy trực tiếp các detector thật & 4 thành phần ML của dq_ew cho cấu hình A..E.
- evaluator.py: Tính toàn bộ business metrics, khoảng tin cậy 95% trên 30 seed, RCA/Impact/Recovery & biểu đồ SVG.
- run_validation.py: Script tái lập toàn bộ CSV/JSON/SVG.
"""
