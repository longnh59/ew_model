# SP-08 — Báo Cáo Đánh Giá Hiệu Năng & Quy Mô (Performance Report)

**Script đo thực tế:** `datamind_deploy/sp08_scale_benchmark.py`
**Môi trường đo:** Windows (PowerShell 5.1), `Python 3.12.13`, 1 tiến trình đơn luồng (chưa chia shard nhiều worker).
**Ngày đo:** `2026-12-23`

> **Tuyên bố minh bạch bắt buộc (Tách rạch ròi Metadata vs Truy vấn CSDL thực):**
> - **Benchmark A (`METADATA_SCHEDULER_ENGINE_SYNTHETIC`)** đo chi phí CPU/RAM/độ trễ của tầng giải quyết lịch nghiệp vụ (`BusinessTimeResolver`) và hàm phát hiện thống kê (`detect.mad_band`) trên **100 / 1.000 / 10.000 monitor giả lập (`source_queries = 0`)**. **KHÔNG tuyên bố đây là phép đo trên 10.000 bảng DWH thật!**
> - **Benchmark B (`REAL_SQLITE_READONLY_QUERIES`)** tạo **100 bảng SQLite thật trên đĩa** (200 dòng/bảng) và thực thi **100 truy vấn SQL chỉ đọc thực tế** qua `MultiDBConnector.collect_metric_readonly` (`mode=ro`, `PRAGMA query_only=1`, timeout guard) + `detect.mad_band`.

---

## 1. Benchmark A — Tầng Lập Lịch & Detector (`METADATA_SCHEDULER_ENGINE_SYNTHETIC`)

| Quy mô monitor | Số truy vấn nguồn | Cảnh báo phát hiện | Wall Time (s) | CPU Time (s) | Peak RAM `tracemalloc` (MB) | Throughput (monitors/s) | p50 (ms) | p95 (ms) |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **100** | 0 | 2 | `0.0235` | `0.0156` | `0.125` | `4,260.6` | `0.1708` | `0.1937` |
| **1.000** | 0 | 20 | `0.1775` | `0.1875` | `0.126` | `5,635.2` | `0.1651` | `0.2027` |
| **10.000** | 0 | 200 | `1.7214` | `1.7031` | `0.402` | `5,809.2` | `0.1677` | `0.1863` |

**Nhận xét kỹ thuật:** Lõi lập lịch thời gian + thuật toán thống kê Python mở rộng tuyến tính gần như hoàn hảo từ `100` lên `10.000` monitor (`~0.17 ms/monitor`, p95 `< 0.21 ms`, peak RAM `< 0.5 MB`). Nút thắt thực tế ở môi trường doanh nghiệp **không nằm ở CPU Python** mà nằm ở **I/O truy vấn CSDL nguồn và giới hạn tải (`max_concurrency`)**.

---

## 2. Benchmark B — Truy Vấn CSDL SQLite Chỉ Đọc Thực Tế (`REAL_SQLITE_READONLY_QUERIES`)

| Quy mô bảng thật | Dòng/bảng | Số truy vấn SQL nguồn | Cảnh báo phát hiện | Wall Time (s) | CPU Time (s) | Peak RAM `tracemalloc` (MB) | Throughput (bảng/s) | p50 (ms) | p95 (ms) |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **100 bảng SQLite** | 200 | **100** | 5 | `0.1133` | `0.1094` | `0.016` | `882.3` | `1.1077` | `1.2114` |

---

## 3. Giới Hạn Môi Trường & Ngoại Suy Cho Hệ Thống Doanh Nghiệp (Giả Định Cần Đo Trên DEV)

- **Giới hạn môi trường đo cục bộ:** Chỉ đo được truy vấn thực trên SQLite đĩa cục bộ (không có độ trễ mạng, không có tải đồng thời của DWH thật). Các hệ CSDL đích (`PostgreSQL`, `SingleStore`, `Oracle`, `SQL Server`, `ClickHouse`, `DuckDB`) chưa cài/chưa có máy chủ đo (`UNVERIFIED`).
- **Tác động của độ trễ DWH thật (giả định):** Với độ trễ push-down `200 ms/truy vấn` và `max_concurrency = 4`:
  - `100` bảng: `~5–15 giây`/chu kỳ.
  - `1.000` bảng: `~50–120 giây`/chu kỳ.
  - `10.000` bảng: cần chia nhóm theo Tier/Domain và chạy nhiều `ew-scheduler` worker dùng PostgreSQL `sp08_worker_lease` (`concurrency` tổng `16–32`) để hoàn tất chu kỳ trong `~2–5 phút` cho bảng Tier 1/2 mà không gây quá tải DWH nguồn.
