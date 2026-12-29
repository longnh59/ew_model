"""SP-M04 (Agent 6): Phân tích Lineage, Nguyên nhân gốc (RCA), Phạm vi ảnh hưởng & Định tuyến chủ sở hữu (DQ-12).

Tái sử dụng chuẩn định danh OpenMetadata (FQN + UUIDv5 ổn định) và mô hình IAM/Owner offline.
Không dựng OpenMetadata thật; không tự động đóng sự cố con khi downstream chưa xác minh phục hồi;
không kết luận nhân quả chỉ từ tương quan thời gian; không tự chốt các quyết định Q đang chờ.
Chỉ dùng thư viện chuẩn Python (R-01).
"""
from collections import deque
import uuid

RCA_ROOT_CANDIDATE = "ROOT_CAUSE_CANDIDATE"
RCA_CONFIRMED_ROOT = "CONFIRMED_ROOT_CAUSE"
RCA_DOWNSTREAM_IMPACT = "DOWNSTREAM_IMPACT"
RCA_CORRELATED = "CORRELATED_INCIDENT"
RCA_INDEPENDENT = "INDEPENDENT_INCIDENT"
RCA_UNKNOWN = "UNKNOWN_CAUSE"

_OM_NAMESPACE = uuid.UUID("6ba7b810-9dad-11d1-80b4-00c04fd430c8")


def om_stable_uuid(fqn):
    return str(uuid.uuid5(_OM_NAMESPACE, str(fqn)))


def build_enterprise_fixture(num_tables=50):
    """Dựng fixture doanh nghiệp offline chuẩn SP-M04 (tối thiểu 5 domain, 50 bảng, 10 pipeline, 10 mart, 5 dashboard, 10 user, 5 team).

    Có thể mở rộng num_tables lên 100 / 1.000 / 5.000 để kiểm thử hiệu năng (scale benchmark).
    """
    domains = ["banking", "ecommerce", "customer", "telecom", "finance"]
    teams = [
        {"team_id": f"team_{d}", "name": f"Đội dữ liệu {d.title()}", "domain": d, "active": True}
        for d in domains
    ]
    users = []
    for i, d in enumerate(domains):
        users.append({"user_id": f"user_{d}_lead", "display_name": f"Lead {d.title()}", "team_id": f"team_{d}", "active": True})
        # 1 user không hoạt động (user_finance_legacy) để kiểm thử kịch bản 8
        is_active = not (d == "finance")
        users.append({"user_id": f"user_{d}_ops", "display_name": f"Ops {d.title()}", "team_id": f"team_{d}", "active": is_active})

    assets = {}
    edges = []  # (upstream_fqn, downstream_fqn, pipeline_id)
    pipelines = []

    # 10 pipeline (2 mỗi domain)
    for idx, d in enumerate(domains):
        pipelines.append({"pipeline_id": f"pipe_{d}_ingest", "domain": d, "owner_team": f"team_{d}", "fqn": f"etl.{d}.pipe_{d}_ingest"})
        pipelines.append({"pipeline_id": f"pipe_{d}_mart", "domain": d, "owner_team": f"team_{d}", "fqn": f"etl.{d}.pipe_{d}_mart"})

    # Bảng dữ liệu (mặc định 50 = 10 bảng / domain: 3 raw, 3 stg, 2 dwh, 2 aux)
    per_domain = max(10, num_tables // len(domains))
    extra = max(0, num_tables - per_domain * len(domains))
    domain_tables = {d: [] for d in domains}

    for d_idx, d in enumerate(domains):
        count_d = per_domain + (1 if d_idx < extra else 0)
        for j in range(count_d):
            layer = "raw" if j < 3 else ("stg" if j < 6 else ("dwh" if j < 8 else "aux"))
            tname = f"{layer}_{d}_t{j+1:02d}"
            fqn = f"dwh.{d}.{tname}"
            tier = 1 if layer == "dwh" else (2 if layer in ("raw", "stg") else 4)
            # Kịch bản 6 (không có owner) trên bảng aux cuối của telecom;
            # Kịch bản 7 (nhiều owner) trên dwh_banking_t07;
            # Kịch bản 8 (owner ngừng hoạt động) trên raw_finance_t02
            if d == "telecom" and j == 9:
                owners = []
            elif d == "banking" and j == 6:
                owners = ["user_banking_lead", "user_banking_ops"]
            elif d == "finance" and j == 1:
                owners = ["user_finance_ops"]  # inactive
            else:
                owners = [f"user_{d}_lead"]

            assets[fqn] = {
                "asset_id": om_stable_uuid(fqn),
                "fqn": fqn,
                "name": tname,
                "asset_type": "table",
                "domain": d,
                "tier": tier,
                "owners": owners,
                "team_id": f"team_{d}" if owners or d != "telecom" or j != 9 else None,
            }
            domain_tables[d].append(fqn)

        # Nối chuỗi lineage chuẩn trong domain: raw -> stg -> dwh
        ts = domain_tables[d]
        edges.append((ts[0], ts[3], f"pipe_{d}_ingest"))
        edges.append((ts[1], ts[4], f"pipe_{d}_ingest"))
        edges.append((ts[2], ts[5], f"pipe_{d}_ingest"))
        edges.append((ts[3], ts[6], f"pipe_{d}_mart"))
        edges.append((ts[4], ts[6], f"pipe_{d}_mart"))  # ts[6] có 2 upstream (multi-upstream!)
        edges.append((ts[5], ts[7], f"pipe_{d}_mart"))
        # Nối thêm các bảng phụ nếu mở rộng scale
        for k in range(8, len(ts)):
            edges.append((ts[k % 3], ts[k], f"pipe_{d}_ingest"))

    # 10 Data Mart / reporting assets (2 mỗi domain) + 5 Dashboards (1 mỗi domain)
    marts = []
    dashboards = []
    for d in domains:
        ts = domain_tables[d]
        for m_i in (1, 2):
            mfqn = f"mart.{d}.rpt_{d}_m{m_i}"
            assets[mfqn] = {
                "asset_id": om_stable_uuid(mfqn),
                "fqn": mfqn,
                "name": f"rpt_{d}_m{m_i}",
                "asset_type": "report",
                "domain": d,
                "tier": 1,
                "owners": [f"user_{d}_lead"],
                "team_id": f"team_{d}",
            }
            marts.append(mfqn)
            edges.append((ts[5 + m_i], mfqn, f"pipe_{d}_mart"))
        dfqn = f"bi.{d}.dash_{d}_exec"
        assets[dfqn] = {
            "asset_id": om_stable_uuid(dfqn),
            "fqn": dfqn,
            "name": f"dash_{d}_exec",
            "asset_type": "dashboard",
            "domain": d,
            "tier": 1,
            "owners": [f"user_{d}_lead"],
            "team_id": f"team_{d}",
        }
        dashboards.append(dfqn)
        edges.append((f"mart.{d}.rpt_{d}_m1", dfqn, f"pipe_{d}_mart"))
        edges.append((f"mart.{d}.rpt_{d}_m2", dfqn, f"pipe_{d}_mart"))

    # Liên kết xuyên domain: banking raw_t01 -> finance rpt_finance_m1 (Kịch bản 9: ảnh hưởng đa domain)
    edges.append((domain_tables["banking"][0], "mart.finance.rpt_finance_m1", "pipe_finance_mart"))
    # Kịch bản 13: bảng Tier 4 (aux_customer_t09) cấp trực tiếp cho báo cáo quan trọng Tier 1 (rpt_finance_m2)
    edges.append((domain_tables["customer"][8], "mart.finance.rpt_finance_m2", "pipe_finance_mart"))

    return {
        "lineage_version": 1,
        "domains": domains,
        "teams": {t["team_id"]: t for t in teams},
        "users": {u["user_id"]: u for u in users},
        "pipelines": pipelines,
        "assets": assets,
        "marts": marts,
        "dashboards": dashboards,
        "edges": edges,
    }


UNASSIGNED_QUEUE = "unassigned_owner_escalation"


def split_owners(owners, users, teams, revoked=()):
    """ISSUE-31: chia người phụ trách theo loại: (người đang hoạt động, nhóm có thật, không còn hiệu lực).

    Owner là dict của OpenMetadata thì theo trường type; là chuỗi thì tra người dùng trước, rồi tới nhóm.
    """
    people, groups, gone = [], [], []
    for o in owners or []:
        name = str(o.get("name") or "") if isinstance(o, dict) else str(o or "")
        kind = str(o.get("type") or "").lower() if isinstance(o, dict) else ""
        if not name:
            continue
        if kind != "team" and (users.get(name) or {}).get("active") and name not in revoked:
            people.append(name)
        elif kind != "user" and name in teams and (kind == "team" or name not in users):
            groups.append(name)
        else:
            gone.append(name)
    return people, groups, gone


class EnterpriseLineageAnalyzer:
    """Phân tích RCA, phạm vi ảnh hưởng downstream, định tuyến chủ sở hữu và xác minh phục hồi."""

    def __init__(self, fixture):
        self.fixture = fixture
        self.lineage_version = int(fixture.get("lineage_version", 1))
        self.assets = fixture["assets"]
        self.users = fixture["users"]
        self.teams = fixture["teams"]
        self.down_adj = {}
        self.up_adj = {}
        self._rebuild_index(fixture.get("edges") or [])

    def _rebuild_index(self, edges):
        self.down_adj = {k: [] for k in self.assets}
        self.up_adj = {k: [] for k in self.assets}
        for up, dn, pipe in edges:
            self.down_adj.setdefault(up, []).append((dn, pipe))
            self.up_adj.setdefault(dn, []).append((up, pipe))

    def update_edges(self, new_edges):
        """Kịch bản 14: Lineage thay đổi trong lúc sự cố đang mở."""
        self.fixture["edges"] = list(new_edges)
        self.lineage_version += 1
        self.fixture["lineage_version"] = self.lineage_version
        self._rebuild_index(new_edges)

    def traverse_downstream(self, start_fqn):
        """Duyệt downstream an toàn với vòng lặp (cycle-safe BFS), ghi nhận rõ cycle_edges."""
        visited = set()
        cycle_edges = []
        queue = deque([(start_fqn, 0)])
        seen_in_path = {start_fqn}
        downstream = []
        while queue:
            cur, depth = queue.popleft()
            for nxt, _ in self.down_adj.get(cur, []):
                if nxt == start_fqn or nxt in seen_in_path:
                    if nxt not in visited:
                        cycle_edges.append((cur, nxt))
                    continue
                if nxt not in visited:
                    visited.add(nxt)
                    seen_in_path.add(nxt)
                    downstream.append(nxt)
                    queue.append((nxt, depth + 1))
        return downstream, cycle_edges

    def traverse_upstream(self, start_fqn):
        visited = set()
        cycle_edges = []
        queue = deque([start_fqn])
        upstream = []
        while queue:
            cur = queue.popleft()
            for prv, _ in self.up_adj.get(cur, []):
                if prv == start_fqn:
                    cycle_edges.append((prv, cur))
                    continue
                if prv not in visited:
                    visited.add(prv)
                    upstream.append(prv)
                    queue.append(prv)
        return upstream, cycle_edges

    def resolve_owner(self, fqn, revoked=()):
        """Định tuyến chủ sở hữu: hỗ trợ nhiều owner, owner ngừng hoạt động và asset không có owner."""
        asset = self.assets.get(fqn)
        if not asset:
            return {"responsible_owners": [], "responsible_team": "unassigned_queue", "owner_status": "UNKNOWN_ASSET"}
        active_owners, owner_teams, inactive_owners = split_owners(asset.get("owners"), self.users, self.teams, revoked)
        team_id = owner_teams[0] if owner_teams else asset.get("team_id")

        if active_owners or owner_teams:
            status = "MULTI_OWNER_ACTIVE" if len(active_owners) + len(owner_teams) > 1 else "ACTIVE_OWNER"
            if inactive_owners:
                status = "PARTIAL_INACTIVE_FILTERED"
            return {"responsible_owners": active_owners, "responsible_team": team_id or "team_queue",
                    "responsible_teams": owner_teams, "owner_status": status}
        if inactive_owners:
            return {
                "responsible_owners": [],
                "responsible_team": team_id or "unassigned_escalation_queue",
                "owner_status": "INACTIVE_OWNER_FALLBACK_TO_TEAM",
                "inactive_owners": inactive_owners,
            }
        return {
            "responsible_owners": [],
            "responsible_team": team_id or "unassigned_owner_escalation",
            "owner_status": "MISSING_OWNER",
        }

    def analyze_incidents(self, active_signals, *, outside_service_hours=False, prev_lineage_version=None):
        """Phân tích RCA, tương quan sự cố & phạm vi tác động doanh nghiệp từ danh sách tín hiệu đang mở.

        active_signals: list[{
            "asset_fqn": str,
            "signal_id": str,
            "evidence": str,
            "severity": "Rất cao"|"Cao"|"Trung bình"|"Thấp",
            "confirmed_root": bool (optional),
            "timestamp": str (optional),
        }]
        """
        by_fqn = {}
        for sig in active_signals:
            by_fqn.setdefault(sig["asset_fqn"], []).append(sig)

        failing_fqns = set(by_fqn.keys())
        incidents = []
        root_fqns = set()

        # Bước 1: Xác định asset nào có upstream đang cùng lỗi (từ đồ thị lineage, KHÔNG suy từ timestamp!)
        upstream_failing_map = {}
        cycle_warnings = {}
        for fqn in sorted(failing_fqns):
            ups, cyc = self.traverse_upstream(fqn)
            cycle_warnings[fqn] = cyc
            failing_ups = [u for u in ups if u in failing_fqns]
            upstream_failing_map[fqn] = failing_ups
            if not failing_ups:
                root_fqns.add(fqn)

        # Trường hợp vòng lặp thuần giữa các asset đang lỗi -> chọn các nút đầu tiên làm ứng viên gốc
        if failing_fqns and not root_fqns:
            root_fqns = set(sorted(failing_fqns))

        # Bước 2: Xây dựng hồ sơ đầy đủ cho từng sự cố (gồm cả gốc và downstream bị ảnh hưởng)
        sev_rank = {"Thấp": 0, "Trung bình": 1, "Cao": 2, "Rất cao": 3}
        pri_matrix = {
            "Rất cao": ["P1", "P1", "P2", "P3"],
            "Cao": ["P1", "P2", "P3", "P4"],
            "Trung bình": ["P2", "P3", "P4", "P4"],
            "Thấp": ["P3", "P4", "P4", "P4"],
        }

        for fqn in sorted(failing_fqns):
            sigs = by_fqn[fqn]
            asset = self.assets.get(fqn) or {"fqn": fqn, "domain": "unknown", "tier": 4, "asset_type": "table"}
            downs, down_cycles = self.traverse_downstream(fqn)
            ups_fail = upstream_failing_map[fqn]
            all_cycles = list(dict.fromkeys(cycle_warnings.get(fqn, []) + down_cycles))

            # Phân loại 6 nhãn RCA chuẩn
            if not ups_fail:
                has_confirmed = any(s.get("confirmed_root") for s in sigs)
                if fqn not in self.assets or (not self.up_adj.get(fqn) and any(s.get("missing_lineage_link") for s in sigs)):
                    rca_class = RCA_UNKNOWN
                elif has_confirmed:
                    rca_class = RCA_CONFIRMED_ROOT
                elif downs and any(d in failing_fqns for d in downs):
                    rca_class = RCA_ROOT_CANDIDATE
                else:
                    # Kiểm tra xem có upstream tồn tại và đều khỏe mạnh hay không
                    rca_class = RCA_INDEPENDENT if self.up_adj.get(fqn) else RCA_ROOT_CANDIDATE
            else:
                rca_class = RCA_DOWNSTREAM_IMPACT

            # Ứng viên nguyên nhân gốc có bằng chứng (không bịa khi không có bằng chứng)
            if rca_class == RCA_DOWNSTREAM_IMPACT:
                # Ưu tiên các root_fqns nằm trong ups_fail
                true_roots = [u for u in ups_fail if u in root_fqns] or ups_fail
                root_candidates = [
                    {
                        "asset_fqn": u,
                        "classification": RCA_CONFIRMED_ROOT if any(s.get("confirmed_root") for s in by_fqn[u]) else RCA_ROOT_CANDIDATE,
                        "evidence": [s["evidence"] for s in by_fqn[u] if s.get("evidence")],
                    }
                    for u in true_roots
                ]
                confidence = "HIGH" if all(c["evidence"] for c in root_candidates) else "MEDIUM"
            elif rca_class == RCA_UNKNOWN:
                root_candidates = [{"asset_fqn": fqn, "classification": RCA_UNKNOWN, "evidence": [s["evidence"] for s in sigs if s.get("evidence")]}]
                confidence = "LOW"
            else:
                root_candidates = [{"asset_fqn": fqn, "classification": rca_class, "evidence": [s["evidence"] for s in sigs if s.get("evidence")]}]
                confidence = "HIGH" if rca_class == RCA_CONFIRMED_ROOT else "MEDIUM"

            impacted_assets = sorted(set(downs))
            impacted_domains = sorted({asset["domain"]} | {self.assets[d]["domain"] for d in impacted_assets if d in self.assets})
            impacted_reports = sorted(d for d in impacted_assets if self.assets.get(d, {}).get("asset_type") == "report")
            impacted_dashboards = sorted(d for d in impacted_assets if self.assets.get(d, {}).get("asset_type") == "dashboard")

            # Kịch bản 13: Tier 4 ảnh hưởng báo cáo quan trọng Tier 1 -> ghi nhận effective_impact_tier & đề xuất nâng mức
            min_down_tier = min([asset["tier"]] + [self.assets[d]["tier"] for d in impacted_assets if d in self.assets])
            cross_tier_esc = (asset["tier"] >= 3 and min_down_tier == 1)

            top_sev = max((s.get("severity") or "Trung bình" for s in sigs), key=lambda x: sev_rank.get(x, 1))
            eff_tier = min_down_tier if cross_tier_esc else asset["tier"]
            priority = pri_matrix.get(top_sev, pri_matrix["Trung bình"])[max(0, min(3, eff_tier - 1))]

            owner_info = self.resolve_owner(fqn)
            suppress_duplicate_notif = (rca_class == RCA_DOWNSTREAM_IMPACT)

            incidents.append({
                "asset_fqn": fqn,
                "asset_id": asset.get("asset_id") or om_stable_uuid(fqn),
                "classification": rca_class,
                "root_cause_candidates": root_candidates,
                "supporting_evidence": [s["evidence"] for s in sigs if s.get("evidence")],
                "impacted_assets": impacted_assets,
                "impacted_business_domains": impacted_domains,
                "impacted_reports": impacted_reports,
                "impacted_dashboards": impacted_dashboards,
                "downstream_count": len(impacted_assets),
                "responsible_owner": owner_info["responsible_owners"],
                "responsible_team": owner_info["responsible_team"],
                "owner_status": owner_info["owner_status"],
                "priority": priority,
                "asset_tier": asset["tier"],
                "effective_impact_tier": eff_tier,
                "cross_tier_escalation_recommended": cross_tier_esc,
                "confidence": confidence,
                "suggested_investigation_steps": [
                    f"Kiểm tra bằng chứng tại ứng viên gốc: {[c['asset_fqn'] for c in root_candidates]}",
                    f"Rà soát {len(impacted_reports)} báo cáo và {len(impacted_dashboards)} dashboard downstream bị ảnh hưởng",
                    "Xác minh đo lại độc lập cả upstream lẫn downstream trước khi đóng thủ công",
                ],
                "suppress_duplicate_notification": suppress_duplicate_notif,
                "lineage_cycle_detected": bool(all_cycles),
                "cycle_edges": all_cycles,
                "outside_service_hours": bool(outside_service_hours),
                "lineage_version": self.lineage_version,
                "lineage_changed_during_incident": (prev_lineage_version is not None and prev_lineage_version != self.lineage_version),
            })

        # Tổng số thông báo phát đi sau khi khử trùng sự cố con
        notified = [inc for inc in incidents if not inc["suppress_duplicate_notification"]]
        return {
            "incidents": incidents,
            "root_incident_count": len(notified),
            "suppressed_child_notifications": len(incidents) - len(notified),
            "deduplication_ratio": round((len(incidents) - len(notified)) / len(incidents), 4) if incidents else 0.0,
        }

    def verify_recovery(self, root_fqn, asset_health_map):
        """Kịch bản 10: Không tự đóng sự cố con khi sự cố gốc phục hồi nếu downstream chưa xác minh PASS."""
        downs, _ = self.traverse_downstream(root_fqn)
        root_ok = asset_health_map.get(root_fqn) == "PASS"
        unrecovered_downstream = [d for d in downs if asset_health_map.get(d) != "PASS"]
        return {
            "root_fqn": root_fqn,
            "root_recovered": root_ok,
            "unrecovered_downstream": unrecovered_downstream,
            "can_close_root": root_ok,
            "can_close_all_downstream": root_ok and len(unrecovered_downstream) == 0,
            "reason_code": "FULL_RECOVERY_VERIFIED" if (root_ok and not unrecovered_downstream) else "DOWNSTREAM_NOT_RECOVERED",
        }
