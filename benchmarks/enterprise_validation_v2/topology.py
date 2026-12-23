"""SP-09 Phase 1: Mô phỏng dữ liệu doanh nghiệp 5 domain, 55 bảng có DAG lineage và 365 ngày lịch sử metric.

Đặc tính mô phỏng thực tế (không dùng dữ liệu thật, không đưa nhãn vào đầu vào detector):
- 5 domain: Banking, Finance, Customer, E-commerce, Telecom (11 bảng/domain = 55 bảng).
- Quan hệ upstream/downstream 4 tầng (raw -> stg -> core -> mart/rpt) + liên kết liên domain.
- 365 ngày lịch sử metric (2026-01-01 .. 2026-12-31) cho từng tài sản.
- Mùa vụ ngày/tuần/tháng (cuối tháng EOM, cuối quý EOQ), ngày lễ VN & sự kiện thương mại (Tết, 30/4-1/5, 2/9, 11/11, 12/12).
- Tăng trưởng tự nhiên (organic growth), thiếu quan sát ngẫu nhiên (MCAR), nhiễu nền có tương quan theo lineage.
- Phân chia thời gian chặt: train (ngày 0..179), validation (180..239), test (240..329), holdout_novel (330..364).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
import math
import random
from typing import Any

START_DATE = date(2026, 1, 1)
NUM_DAYS = 365
DATES_365: tuple[str, ...] = tuple((START_DATE + timedelta(days=i)).isoformat() for i in range(NUM_DAYS))

# Phân chia theo thời gian (strict temporal split)
SPLIT_BOUNDS: dict[str, tuple[int, int]] = {
    "train": (0, 179),           # 180 ngày (2026-01-01 .. 2026-06-29)
    "validation": (180, 239),    # 60 ngày  (2026-06-30 .. 2026-08-28)
    "test": (240, 329),          # 90 ngày  (2026-08-29 .. 2026-11-26)
    "holdout_novel": (330, 364), # 35 ngày  (2026-11-27 .. 2026-12-31)
}

TRAIN_SEEDS: tuple[int, ...] = tuple(range(1001, 1011))  # 10 seed huấn luyện tách biệt
EVAL_SEEDS: tuple[int, ...] = tuple(range(2001, 2031))   # 30 seed kiểm định độc lập

# Ngày lễ Việt Nam & sự kiện nghiệp vụ năm 2026
VN_HOLIDAYS: dict[str, tuple[str, float]] = {
    "2026-01-01": ("Tết Dương lịch", 0.68),
    "2026-02-16": ("Giao thừa Tết Nguyên đán", 0.58),
    "2026-02-17": ("Mùng 1 Tết Nguyên đán", 0.42),
    "2026-02-18": ("Mùng 2 Tết Nguyên đán", 0.48),
    "2026-02-19": ("Mùng 3 Tết Nguyên đán", 0.55),
    "2026-02-20": ("Mùng 4 Tết Nguyên đán", 0.65),
    "2026-04-26": ("Giỗ Tổ Hùng Vương", 0.78),
    "2026-04-30": ("Ngày Giải phóng miền Nam", 0.66),
    "2026-05-01": ("Ngày Quốc tế Lao động", 0.64),
    "2026-09-02": ("Ngày Quốc khánh 2/9", 0.67),
}

BUSINESS_EVENTS: dict[str, tuple[str, float, tuple[str, ...]]] = {
    "2026-03-08": ("Sự kiện 8/3", 1.24, ("ecommerce", "banking")),
    "2026-06-06": ("Siêu sale 6/6", 1.38, ("ecommerce", "banking")),
    "2026-09-09": ("Siêu sale 9/9", 1.42, ("ecommerce", "banking")),
    "2026-10-20": ("Sự kiện 20/10", 1.22, ("ecommerce", "banking")),
    "2026-11-11": ("Siêu sale 11/11", 1.65, ("ecommerce", "banking", "finance")),
    "2026-11-27": ("Black Friday", 1.52, ("ecommerce", "banking", "finance")),
    "2026-12-12": ("Siêu sale 12/12", 1.58, ("ecommerce", "banking", "finance")),
}

PROVINCES: tuple[str, ...] = (
    "HaNoi", "HoChiMinh", "DaNang", "HaiPhong", "CanTho",
    "BinhDuong", "DongNai", "NgheAn", "ThanhHoa", "LaoCai",
)

CHANNELS: tuple[str, ...] = ("MOBILE_APP", "WEB", "POS", "BRANCH", "PARTNER_API")


@dataclass(frozen=True)
class AssetSpec:
    fqn: str
    table_name: str
    domain: str
    layer: str  # raw | stg | core | mart | rpt
    tier: int
    owner: str
    team: str
    upstreams: tuple[str, ...]
    base_rows: float
    base_revenue: float
    growth_annual: float
    weekday_profile: tuple[float, ...]  # 7 giá trị T2..CN
    eom_boost: float
    holiday_sensitivity: float  # 0.0..1.0
    sla_deadline_min: float
    storage_limit_gb: float


def _build_domain_specs() -> list[AssetSpec]:
    """Xây dựng 55 bảng thuộc 5 domain (11 bảng/domain) với đồ thị DAG lineage thực tế."""
    specs: list[AssetSpec] = []

    domain_cfg = {
        "banking": {
            "owner": "usr_de_bank", "team": "team_banking", "growth": 0.16,
            "weekday": (1.12, 1.08, 1.06, 1.07, 1.15, 0.78, 0.74), "eom": 1.28, "hol": 0.85,
            "tables": [
                ("raw_core_txn", "raw", 1, (), 450_000, 125_000_000_000.0, 240.0, 2000.0),
                ("raw_card_auth", "raw", 1, (), 320_000, 48_000_000_000.0, 180.0, 1500.0),
                ("raw_loan_account", "raw", 2, (), 85_000, 310_000_000_000.0, 240.0, 900.0),
                ("raw_fx_rates", "raw", 2, (), 1_200, 0.0, 120.0, 100.0),
                ("stg_core_txn_clean", "stg", 1, ("dwh.banking.raw_core_txn",), 448_000, 124_800_000_000.0, 240.0, 2200.0),
                ("stg_card_settlement", "stg", 1, ("dwh.banking.raw_card_auth", "dwh.banking.raw_fx_rates"), 318_000, 47_900_000_000.0, 210.0, 1600.0),
                ("stg_loan_schedule", "stg", 2, ("dwh.banking.raw_loan_account",), 84_500, 309_500_000_000.0, 270.0, 950.0),
                ("core_payment_ledger", "core", 1, ("dwh.banking.stg_core_txn_clean", "dwh.banking.stg_card_settlement", "dwh.customer.core_customer_golden"), 760_000, 172_700_000_000.0, 240.0, 3500.0),
                ("core_credit_exposure", "core", 1, ("dwh.banking.stg_loan_schedule", "dwh.customer.core_customer_golden"), 84_500, 309_500_000_000.0, 300.0, 1200.0),
                ("mart_daily_liquidity", "mart", 1, ("dwh.banking.core_payment_ledger", "dwh.banking.core_credit_exposure"), 4_200, 482_200_000_000.0, 300.0, 500.0),
                ("rpt_sbv_regulatory", "rpt", 1, ("dwh.banking.mart_daily_liquidity",), 640, 482_200_000_000.0, 360.0, 250.0),
            ],
        },
        "finance": {
            "owner": "usr_de_fin", "team": "team_finance", "growth": 0.14,
            "weekday": (1.10, 1.08, 1.07, 1.06, 1.14, 0.80, 0.75), "eom": 1.45, "hol": 0.90,
            "tables": [
                ("raw_gl_journal", "raw", 1, (), 180_000, 220_000_000_000.0, 240.0, 1600.0),
                ("raw_ap_invoices", "raw", 2, (), 42_000, 36_000_000_000.0, 240.0, 700.0),
                ("raw_ar_receipts", "raw", 2, (), 68_000, 54_000_000_000.0, 240.0, 800.0),
                ("raw_cost_center", "raw", 3, (), 2_500, 0.0, 180.0, 120.0),
                ("stg_gl_validated", "stg", 1, ("dwh.finance.raw_gl_journal", "dwh.banking.core_payment_ledger"), 210_000, 392_700_000_000.0, 270.0, 2100.0),
                ("stg_ar_ap_matched", "stg", 2, ("dwh.finance.raw_ap_invoices", "dwh.finance.raw_ar_receipts", "dwh.ecommerce.core_order_revenue"), 110_000, 90_000_000_000.0, 270.0, 1100.0),
                ("stg_cost_alloc", "stg", 3, ("dwh.finance.raw_cost_center", "dwh.finance.raw_ap_invoices"), 44_000, 36_000_000_000.0, 300.0, 600.0),
                ("core_general_ledger", "core", 1, ("dwh.finance.stg_gl_validated", "dwh.finance.stg_ar_ap_matched"), 315_000, 482_700_000_000.0, 300.0, 2800.0),
                ("core_revenue_recon", "core", 1, ("dwh.finance.core_general_ledger", "dwh.ecommerce.core_order_revenue", "dwh.telecom.core_billing_revenue"), 195_000, 520_000_000_000.0, 300.0, 1800.0),
                ("mart_pnl_daily", "mart", 1, ("dwh.finance.core_revenue_recon", "dwh.finance.stg_cost_alloc"), 3_600, 520_000_000_000.0, 360.0, 450.0),
                ("rpt_cfo_executive", "rpt", 1, ("dwh.finance.mart_pnl_daily",), 320, 520_000_000_000.0, 390.0, 200.0),
            ],
        },
        "customer": {
            "owner": "usr_de_cust", "team": "team_customer", "growth": 0.18,
            "weekday": (1.05, 1.04, 1.04, 1.05, 1.08, 0.88, 0.86), "eom": 1.12, "hol": 0.70,
            "tables": [
                ("raw_crm_profile", "raw", 1, (), 95_000, 0.0, 180.0, 1200.0),
                ("raw_kyc_documents", "raw", 1, (), 32_000, 0.0, 180.0, 800.0),
                ("raw_consent_log", "raw", 2, (), 140_000, 0.0, 180.0, 900.0),
                ("raw_province_dim", "raw", 3, (), 63, 0.0, 120.0, 50.0),
                ("stg_crm_dedup", "stg", 1, ("dwh.customer.raw_crm_profile", "dwh.customer.raw_province_dim"), 94_500, 0.0, 210.0, 1300.0),
                ("stg_kyc_verified", "stg", 1, ("dwh.customer.raw_kyc_documents",), 31_800, 0.0, 210.0, 850.0),
                ("stg_consent_active", "stg", 2, ("dwh.customer.raw_consent_log",), 139_000, 0.0, 210.0, 920.0),
                ("core_customer_golden", "core", 1, ("dwh.customer.stg_crm_dedup", "dwh.customer.stg_kyc_verified"), 94_000, 0.0, 240.0, 1800.0),
                ("core_customer_360", "core", 2, ("dwh.customer.core_customer_golden", "dwh.customer.stg_consent_active"), 94_000, 0.0, 270.0, 2000.0),
                ("mart_segment_cohort", "mart", 2, ("dwh.customer.core_customer_360",), 6_400, 0.0, 300.0, 400.0),
                ("rpt_churn_risk", "rpt", 3, ("dwh.customer.mart_segment_cohort",), 1_200, 0.0, 360.0, 200.0),
            ],
        },
        "ecommerce": {
            "owner": "usr_de_ecom", "team": "team_ecommerce", "growth": 0.24,
            "weekday": (0.94, 0.92, 0.95, 0.98, 1.08, 1.12, 1.01), "eom": 1.15, "hol": 0.60,
            "tables": [
                ("raw_orders", "raw", 1, (), 280_000, 62_000_000_000.0, 180.0, 1900.0),
                ("raw_order_items", "raw", 1, (), 710_000, 62_000_000_000.0, 180.0, 2600.0),
                ("raw_payment_gateway", "raw", 1, (), 275_000, 61_500_000_000.0, 180.0, 1500.0),
                ("raw_clickstream", "raw", 4, (), 4_500_000, 0.0, 300.0, 4000.0),
                ("stg_orders_enriched", "stg", 1, ("dwh.ecommerce.raw_orders", "dwh.customer.core_customer_golden"), 279_000, 61_900_000_000.0, 210.0, 2100.0),
                ("stg_items_priced", "stg", 2, ("dwh.ecommerce.raw_order_items",), 708_000, 61_900_000_000.0, 210.0, 2700.0),
                ("stg_payment_capture", "stg", 1, ("dwh.ecommerce.raw_payment_gateway",), 274_500, 61_400_000_000.0, 210.0, 1600.0),
                ("core_order_revenue", "core", 1, ("dwh.ecommerce.stg_orders_enriched", "dwh.ecommerce.stg_items_priced", "dwh.ecommerce.stg_payment_capture"), 278_500, 61_400_000_000.0, 240.0, 2400.0),
                ("core_funnel_sessions", "core", 3, ("dwh.ecommerce.raw_clickstream", "dwh.ecommerce.stg_orders_enriched"), 1_200_000, 0.0, 300.0, 3200.0),
                ("mart_gmv_province", "mart", 2, ("dwh.ecommerce.core_order_revenue",), 12_600, 61_400_000_000.0, 270.0, 500.0),
                ("rpt_commercial_kpi", "rpt", 2, ("dwh.ecommerce.mart_gmv_province", "dwh.ecommerce.core_funnel_sessions"), 850, 61_400_000_000.0, 330.0, 250.0),
            ],
        },
        "telecom": {
            "owner": "usr_de_tel", "team": "team_telecom", "growth": 0.12,
            "weekday": (1.02, 1.01, 1.01, 1.02, 1.04, 0.96, 0.94), "eom": 1.18, "hol": 0.45,
            "tables": [
                ("raw_cdr_voice", "raw", 1, (), 3_200_000, 18_500_000_000.0, 240.0, 5000.0),
                ("raw_cdr_data", "raw", 1, (), 6_800_000, 34_000_000_000.0, 240.0, 8000.0),
                ("raw_topup_recharge", "raw", 1, (), 520_000, 41_000_000_000.0, 180.0, 1800.0),
                ("raw_cell_tower_kpi", "raw", 4, (), 180_000, 0.0, 300.0, 1400.0),
                ("stg_cdr_rated", "stg", 1, ("dwh.telecom.raw_cdr_voice", "dwh.telecom.raw_cdr_data"), 9_950_000, 52_500_000_000.0, 270.0, 9500.0),
                ("stg_topup_settled", "stg", 1, ("dwh.telecom.raw_topup_recharge", "dwh.customer.core_customer_golden"), 519_000, 40_900_000_000.0, 210.0, 1900.0),
                ("stg_network_quality", "stg", 3, ("dwh.telecom.raw_cell_tower_kpi",), 179_500, 0.0, 330.0, 1500.0),
                ("core_billing_revenue", "core", 1, ("dwh.telecom.stg_cdr_rated", "dwh.telecom.stg_topup_settled"), 1_850_000, 93_400_000_000.0, 300.0, 6000.0),
                ("core_subscriber_usage", "core", 2, ("dwh.telecom.stg_cdr_rated", "dwh.customer.core_customer_golden"), 1_850_000, 0.0, 330.0, 5500.0),
                ("mart_arpu_region", "mart", 2, ("dwh.telecom.core_billing_revenue", "dwh.telecom.core_subscriber_usage"), 18_900, 93_400_000_000.0, 360.0, 800.0),
                ("rpt_network_sla", "rpt", 3, ("dwh.telecom.mart_arpu_region", "dwh.telecom.stg_network_quality"), 1_500, 93_400_000_000.0, 390.0, 350.0),
            ],
        },
    }

    for dom, cfg in domain_cfg.items():
        for tname, layer, tier, ups, rows, rev, sla_m, stor_lim in cfg["tables"]:
            specs.append(AssetSpec(
                fqn=f"dwh.{dom}.{tname}",
                table_name=tname,
                domain=dom,
                layer=layer,
                tier=tier,
                owner=cfg["owner"],
                team=cfg["team"],
                upstreams=tuple(ups),
                base_rows=float(rows),
                base_revenue=float(rev),
                growth_annual=float(cfg["growth"]),
                weekday_profile=tuple(cfg["weekday"]),
                eom_boost=float(cfg["eom"]),
                holiday_sensitivity=float(cfg["hol"]),
                sla_deadline_min=float(sla_m),
                storage_limit_gb=float(stor_lim),
            ))
    return specs


ASSET_SPECS: tuple[AssetSpec, ...] = tuple(_build_domain_specs())
ASSETS_BY_FQN: dict[str, AssetSpec] = {a.fqn: a for a in ASSET_SPECS}


def build_lineage_graph() -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    """Trả (upstreams_map, downstreams_map) trên toàn bộ 55 bảng."""
    ups: dict[str, list[str]] = {a.fqn: list(a.upstreams) for a in ASSET_SPECS}
    dns: dict[str, list[str]] = {a.fqn: [] for a in ASSET_SPECS}
    for a in ASSET_SPECS:
        for u in a.upstreams:
            if u in dns:
                dns[u].append(a.fqn)
    return ups, dns


def get_all_downstream(fqn: str, dns_map: dict[str, list[str]] | None = None) -> list[str]:
    """Duyệt BFS trả toàn bộ tài sản downstream chịu ảnh hưởng trực tiếp & gián tiếp."""
    if dns_map is None:
        _, dns_map = build_lineage_graph()
    visited: list[str] = []
    seen = {fqn}
    queue = list(dns_map.get(fqn, []))
    while queue:
        cur = queue.pop(0)
        if cur in seen:
            continue
        seen.add(cur)
        visited.append(cur)
        queue.extend(dns_map.get(cur, []))
    return visited


def _is_eom(d: date) -> bool:
    return (d + timedelta(days=1)).month != d.month


def _is_eoq(d: date) -> bool:
    return _is_eom(d) and d.month in (3, 6, 9, 12)


def generate_enterprise_baseline(seed: int, *, num_days: int = NUM_DAYS) -> dict[str, Any]:
    """Sinh bộ dữ liệu nền 365 ngày có tương quan nghiệp vụ cho 55 bảng thuộc 5 domain.

    Không chứa bất kỳ nhãn ground-truth lỗi nào (thuần dữ liệu quan sát bình thường có mùa vụ, lễ, tăng trưởng,
    thiếu quan sát MCAR ~1.2% và tương quan nhân tử domain/lineage).
    """
    rng = random.Random(seed)
    dates = [DATES_365[i] if i < len(DATES_365) else (START_DATE + timedelta(days=i)).isoformat() for i in range(num_days)]

    # Nhân tử vĩ mô theo ngày & theo domain để tạo tương quan thật giữa các bảng cùng domain
    domain_daily_shock: dict[str, list[float]] = {
        dom: [1.0 + rng.gauss(0.0, 0.022) for _ in range(num_days)]
        for dom in ("banking", "finance", "customer", "ecommerce", "telecom")
    }

    # Thứ tự topo (raw -> stg -> core -> mart -> rpt) để downstream kế thừa biến động upstream
    layer_rank = {"raw": 0, "stg": 1, "core": 2, "mart": 3, "rpt": 4}
    ordered_assets = sorted(ASSET_SPECS, key=lambda a: (layer_rank[a.layer], a.fqn))

    series_by_fqn: dict[str, dict[str, list[Any]]] = {}
    for asset in ordered_assets:
        row_count: list[float | None] = []
        revenue: list[float | None] = []
        null_rate: list[float | None] = []
        dup_rate: list[float | None] = []
        fk_orphan_rate: list[float | None] = []
        freshness_delay_min: list[float | None] = []
        pipeline_runtime_min: list[float | None] = []
        storage_gb: list[float] = []
        province_shares: list[dict[str, float]] = []
        channel_shares: list[dict[str, float]] = []

        # Tỷ trọng nền theo tỉnh (10 tỉnh) và kênh (5 kênh)
        raw_p = [0.24, 0.28, 0.09, 0.08, 0.06, 0.07, 0.06, 0.05, 0.04, 0.03]
        raw_c = [0.46, 0.24, 0.14, 0.09, 0.07]
        stor = asset.storage_limit_gb * (0.42 + rng.uniform(0.0, 0.08))
        stor_daily_inc = (asset.storage_limit_gb * 0.28) / max(num_days, 1)

        for t in range(num_days):
            d_obj = START_DATE + timedelta(days=t)
            d_str = dates[t]
            dow = d_obj.weekday()

            # 1. Tăng trưởng tự nhiên + mùa vụ tuần + cuối tháng/cuối quý + lễ/sự kiện
            growth_mult = 1.0 + asset.growth_annual * (t / 365.0)
            weekly_mult = asset.weekday_profile[dow]
            monthly_mult = 1.0 + 0.045 * math.sin(2.0 * math.pi * d_obj.day / 30.4)
            eom_mult = asset.eom_boost if _is_eom(d_obj) else 1.0
            if _is_eoq(d_obj):
                eom_mult *= 1.08

            hol_mult = 1.0
            if d_str in VN_HOLIDAYS:
                _, raw_h = VN_HOLIDAYS[d_str]
                hol_mult = 1.0 - asset.holiday_sensitivity * (1.0 - raw_h)
            if d_str in BUSINESS_EVENTS:
                _, ev_m, ev_doms = BUSINESS_EVENTS[d_str]
                if asset.domain in ev_doms:
                    hol_mult *= ev_m

            # Kế thừa dao động từ upstream nếu có
            up_ratio = 1.0
            valid_ups = [u for u in asset.upstreams if u in series_by_fqn and series_by_fqn[u]["row_count"][t] is not None]
            if valid_ups:
                ratios = []
                for u in valid_ups:
                    u_spec = ASSETS_BY_FQN[u]
                    u_val = float(series_by_fqn[u]["row_count"][t])
                    ratios.append(u_val / max(u_spec.base_rows * growth_mult, 1.0))
                up_ratio = 0.55 + 0.45 * (sum(ratios) / len(ratios))

            dom_shock = domain_daily_shock[asset.domain][t]
            local_noise = 1.0 + rng.gauss(0.0, 0.025)
            mult = growth_mult * weekly_mult * monthly_mult * eom_mult * hol_mult * dom_shock * local_noise
            if valid_ups:
                mult = 0.72 * mult + 0.28 * (growth_mult * up_ratio)

            # Thiếu quan sát ngẫu nhiên (MCAR ~1.2% ngày trên bảng Tier >= 2, tránh ngày đầu/cuối)
            is_mcar_missing = (asset.tier >= 2 and 15 <= t <= num_days - 10 and rng.random() < 0.012)
            if is_mcar_missing:
                row_count.append(None)
                revenue.append(None)
                null_rate.append(None)
                dup_rate.append(None)
                fk_orphan_rate.append(None)
                freshness_delay_min.append(None)
                pipeline_runtime_min.append(None)
            else:
                rc = max(10.0, round(asset.base_rows * mult, 1))
                rev = round(asset.base_revenue * mult * (1.0 + rng.gauss(0.0, 0.012)), 2) if asset.base_revenue > 0 else 0.0
                nr = max(0.0, round(0.015 + rng.gauss(0.0, 0.0022), 6))
                dr_val = max(0.0, round(0.0004 + abs(rng.gauss(0.0, 0.00025)), 6))
                fk_val = max(0.0, round(0.0006 + abs(rng.gauss(0.0, 0.0003)), 6))
                f_delay = max(1.0, round(12.0 + rng.gauss(0.0, 2.5) + (4.0 if _is_eom(d_obj) else 0.0), 2))
                p_run = max(5.0, round(32.0 * (0.85 + 0.15 * mult) + rng.gauss(0.0, 2.4), 2))

                row_count.append(rc)
                revenue.append(rev)
                null_rate.append(nr)
                dup_rate.append(dr_val)
                fk_orphan_rate.append(fk_val)
                freshness_delay_min.append(f_delay)
                pipeline_runtime_min.append(p_run)

            stor = round(stor + stor_daily_inc * (0.9 + 0.2 * rng.random()), 3)
            storage_gb.append(stor)

            p_noisy = [max(0.005, x * (1.0 + rng.gauss(0.0, 0.03))) for x in raw_p]
            p_sum = sum(p_noisy)
            province_shares.append({PROVINCES[i]: round(p_noisy[i] / p_sum, 5) for i in range(len(PROVINCES))})

            c_noisy = [max(0.005, x * (1.0 + rng.gauss(0.0, 0.035))) for x in raw_c]
            c_sum = sum(c_noisy)
            channel_shares.append({CHANNELS[i]: round(c_noisy[i] / c_sum, 5) for i in range(len(CHANNELS))})

        series_by_fqn[asset.fqn] = {
            "row_count": row_count,
            "revenue": revenue,
            "null_rate": null_rate,
            "dup_rate": dup_rate,
            "fk_orphan_rate": fk_orphan_rate,
            "freshness_delay_min": freshness_delay_min,
            "pipeline_runtime_min": pipeline_runtime_min,
            "storage_gb": storage_gb,
            "province_shares": province_shares,
            "channel_shares": channel_shares,
        }

    ups_map, dns_map = build_lineage_graph()
    return {
        "seed": seed,
        "dates": dates,
        "num_days": num_days,
        "domains": ("banking", "finance", "customer", "ecommerce", "telecom"),
        "assets": {a.fqn: a for a in ASSET_SPECS},
        "upstreams": ups_map,
        "downstreams": dns_map,
        "holidays": dict(VN_HOLIDAYS),
        "business_events": dict(BUSINESS_EVENTS),
        "series": series_by_fqn,
    }
