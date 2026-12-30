"""SP-M05 (Agent 3): Danh tính mô phỏng OpenMetadata & Phân quyền RBAC phía backend (Offline).

Nguyên tắc bắt buộc:
- Không xây dựng hệ thống quản lý mật khẩu Production riêng.
- Không tin role tự khai báo từ client; mọi request đều xác thực qua session_id ánh xạ server-side.
- Ẩn menu không thay thế kiểm tra quyền phía backend.
- Không cho phép chuyển danh tính demo khi production_mode=True.
- Tái sử dụng chuẩn thực thể OpenMetadata (User, Team, Domain, Owner).
"""

DOMAINS = (
    {"id": "banking", "name_vi": "Ngân hàng & Giao dịch", "data_product": "Core Banking Ledger"},
    {"id": "ecommerce", "name_vi": "Thương mại điện tử", "data_product": "Omnichannel Orders"},
    {"id": "customer", "name_vi": "Quản trị khách hàng", "data_product": "Customer 360"},
    {"id": "telecom", "name_vi": "Viễn thông & Cước", "data_product": "Telecom Usage & Billing"},
    {"id": "finance", "name_vi": "Tài chính & Báo cáo", "data_product": "Executive Finance Reporting"},
)

ROLE_PERMISSIONS = {
    "Data Engineer": frozenset({
        "view_workspace", "view_data_health", "view_asset", "view_incidents",
        "claim_incident", "assign_incident", "use_ai_advisor", "propose_plan",
        "simulate_plan", "remeasure_incident", "close_incident", "view_audit",
        "view_monitors", "configure_monitor", "register_table",
    }),
    "Data Steward": frozenset({
        "view_workspace", "view_data_health", "view_asset", "view_incidents",
        "use_ai_advisor", "propose_plan", "verify_recovery", "view_monitors",
        "configure_monitor", "manage_exceptions", "view_audit",
    }),
    "Data Owner": frozenset({
        "view_workspace", "view_data_health", "view_asset", "view_incidents",
        "use_ai_advisor", "approve_plan", "reject_plan", "confirm_tier",
        "manage_exceptions", "close_incident", "view_audit",
    }),
    "Data Platform Ops": frozenset({
        "view_workspace", "view_data_health", "view_asset", "view_incidents",
        "claim_incident", "assign_incident", "transfer_team", "use_ai_advisor",
        "propose_plan", "simulate_plan", "execute_plan", "remeasure_incident", "close_incident",
        "view_monitors", "view_governance", "view_audit", "manage_sync",
    }),
    "Manager": frozenset({
        "view_workspace", "view_data_health", "view_asset", "view_incidents",
        "view_audit", "view_governance", "view_kpi_reports",
    }),
    "Administrator": frozenset({
        "view_workspace", "view_data_health", "view_asset", "view_incidents",
        "claim_incident", "assign_incident", "transfer_team", "use_ai_advisor",
        "propose_plan", "approve_plan", "reject_plan", "simulate_plan", "execute_plan", "remeasure_incident",
        "close_incident", "view_monitors", "configure_monitor", "activate_monitor", "register_table",
        "view_governance", "manage_governance", "view_audit", "manage_sync",
        "reset_demo",
    }),
    "NoAccess": frozenset(),
}

TEAMS = (
    {"team_id": "team_banking", "name": "Đội Dữ liệu Ngân hàng", "domain": "banking", "oncall_assigned": True, "om_managed": True},
    {"team_id": "team_ecommerce", "name": "Đội Dữ liệu TMĐT", "domain": "ecommerce", "oncall_assigned": True, "om_managed": True},
    {"team_id": "team_customer", "name": "Đội Dữ liệu Khách hàng", "domain": "customer", "oncall_assigned": True, "om_managed": True},
    {"team_id": "team_telecom", "name": "Đội Dữ liệu Viễn thông", "domain": "telecom", "oncall_assigned": False, "om_managed": True},  # Team chưa có người trực
    {"team_id": "team_finance", "name": "Đội Tài chính & Báo cáo", "domain": "finance", "oncall_assigned": True, "om_managed": True},
)

# 12 người dùng giả lập phủ đủ 6 vai trò + user nhiều team + owner ngừng hoạt động + user không quyền
USERS = (
    {"user_id": "usr_de_bank", "session_id": "sess-de-bank", "display_name": "Kỹ sư Dữ liệu — Ngân hàng & Tài chính", "role": "Data Engineer", "teams": ["team_banking", "team_finance"], "domains": ["banking", "finance"], "active": True, "source": "OM_SIMULATED"},
    {"user_id": "usr_de_ecom", "session_id": "sess-de-ecom", "display_name": "Kỹ sư Dữ liệu — TMĐT", "role": "Data Engineer", "teams": ["team_ecommerce"], "domains": ["ecommerce"], "active": True, "source": "OM_SIMULATED"},
    {"user_id": "usr_de_tel", "session_id": "sess-de-tel", "display_name": "Kỹ sư Dữ liệu — Viễn thông", "role": "Data Engineer", "teams": ["team_telecom"], "domains": ["telecom"], "active": True, "source": "OM_SIMULATED"},
    {"user_id": "usr_st_fin", "session_id": "sess-st-fin", "display_name": "Data Steward — Tài chính & Ngân hàng", "role": "Data Steward", "teams": ["team_finance", "team_banking"], "domains": ["finance", "banking"], "active": True, "source": "OM_SIMULATED"},
    {"user_id": "usr_st_cust", "session_id": "sess-st-cust", "display_name": "Data Steward — Khách hàng & TMĐT", "role": "Data Steward", "teams": ["team_customer", "team_ecommerce"], "domains": ["customer", "ecommerce"], "active": True, "source": "OM_SIMULATED"},
    {"user_id": "usr_own_bank", "session_id": "sess-own-bank", "display_name": "Data Owner — Khối Ngân hàng & Tài chính", "role": "Data Owner", "teams": ["team_banking", "team_finance"], "domains": ["banking", "finance"], "active": True, "source": "OM_SIMULATED"},
    {"user_id": "usr_own_ecom", "session_id": "sess-own-ecom", "display_name": "Data Owner — Khối TMĐT & Khách hàng", "role": "Data Owner", "teams": ["team_ecommerce", "team_customer"], "domains": ["ecommerce", "customer"], "active": True, "source": "OM_SIMULATED"},
    {"user_id": "usr_ops_core", "session_id": "sess-ops-core", "display_name": "Data Platform Ops — Điều phối toàn hệ thống", "role": "Data Platform Ops", "teams": ["team_banking", "team_ecommerce", "team_customer", "team_telecom", "team_finance"], "domains": ["*"], "active": True, "source": "OM_SIMULATED"},
    {"user_id": "usr_mgr_exec", "session_id": "sess-mgr-exec", "display_name": "Quản lý điều hành — Tổng hợp KPI & SLA", "role": "Manager", "teams": ["team_finance"], "domains": ["*"], "active": True, "source": "OM_SIMULATED"},
    {"user_id": "usr_admin_sys", "session_id": "sess-admin-sys", "display_name": "Quản trị hệ thống — OpenMetadata & Chính sách", "role": "Administrator", "teams": ["team_banking", "team_finance"], "domains": ["*"], "active": True, "source": "OM_SIMULATED"},
    {"user_id": "usr_inactive_fin", "session_id": "sess-inactive-fin", "display_name": "Chủ sở hữu cũ (Ngừng hoạt động)", "role": "Data Owner", "teams": ["team_finance"], "domains": ["finance"], "active": False, "source": "OM_SIMULATED"},
    {"user_id": "usr_no_access", "session_id": "sess-no-access", "display_name": "Tài khoản khách (Không có quyền)", "role": "NoAccess", "teams": [], "domains": [], "active": True, "source": "OM_SIMULATED"},
)

NAV_GROUPS = (
    {"id": "my_workspace", "label": "Công việc của tôi", "icon": "work", "required_perm": "view_workspace"},
    {"id": "incident_center", "label": "Sự cố", "icon": "incident", "required_perm": "view_incidents"},
    {"id": "data_health", "label": "Sức khỏe dữ liệu", "icon": "health", "required_perm": "view_data_health"},
    {"id": "ai_advisor", "label": "Trợ lý AI", "icon": "ai", "required_perm": "use_ai_advisor"},
    {"id": "sources", "label": "Kết nối dữ liệu", "icon": "database", "required_perm": "view_workspace"},
    {"id": "monitor_config", "label": "Giám sát", "icon": "config", "required_perm": "view_monitors"},
    {"id": "governance", "label": "Quản trị hệ thống", "icon": "gov", "required_perm": "view_governance"},
)


# Demo-only account limits. A tenant is an organizational label, never a grant.
DEMO_UNITS = {"banking": "Ngân hàng", "finance": "Tài chính", "ecommerce": "Thương mại điện tử",
              "customer": "Khách hàng", "telecom": "Viễn thông", "central": "Toàn hệ thống"}
DEMO_GROUPS = {"DE": "Kỹ thuật dữ liệu", "DQ": "Chất lượng dữ liệu", "OPS": "Vận hành", "BIZ": "Nghiệp vụ"}
LIMITS = {
    "view_data_health": {"view_asset"},
    "view_monitors": {"configure_monitor", "activate_monitor", "register_table"},
    "view_governance": {"manage_sync", "manage_governance", "reset_demo"},
    "claim_incident": set(), "assign_incident": {"transfer_team"},
    "close_incident": set(), "remeasure_incident": set(),
}


class SPM05IamDirectory:
    """Kho danh tính & kiểm quyền RBAC mô phỏng OpenMetadata cho SP-M05."""

    def __init__(self, *, production_mode=False):
        self.production_mode = bool(production_mode)
        self.revoked_sessions = set()
        self.limits = {}
        self.revoked_users = set()
        # SP-06: Ngoài chế độ demo không tải danh tính fixture offline (từ chối mặc định nếu không nối OM/OIDC)
        if self.production_mode:
            self.users_by_session = {}
            self.users_by_id = {}
            self.teams_by_id = {}
            self.domains_by_id = {}
        else:
            self.users_by_session = {u["session_id"]: dict(u) for u in USERS}
            self.users_by_id = {u["user_id"]: dict(u) for u in USERS}
            self.teams_by_id = {t["team_id"]: dict(t) for t in TEAMS}
            self.domains_by_id = {d["id"]: dict(d) for d in DOMAINS}

    def account(self, u):
        if u["user_id"] in self.limits:
            return self.limits[u["user_id"]]
        domain = next(iter(u["domains"]), "")
        group = {"Data Engineer": "DE", "Data Steward": "DQ", "Data Platform Ops": "OPS",
                 "Administrator": "OPS"}.get(u["role"], "BIZ")
        return {"unit": domain if domain in DEMO_UNITS else "central", "group": group,
                "denied": [], "version": 0}

    def effective(self, u):
        perms = set(ROLE_PERMISSIONS.get(u["role"], ()))
        for key in self.account(u)["denied"]:
            perms.discard(key)
            perms.difference_update(LIMITS[key])
        return sorted(perms) if u["active"] and u["user_id"] not in self.revoked_users else []

    def revoke_session(self, session_id):
        """Thu hồi tức thời 1 phiên làm việc."""
        if session_id:
            self.revoked_sessions.add(str(session_id).strip())

    def revoke_user(self, user_id):
        """Thu hồi quyền tức thời theo user_id."""
        if user_id:
            self.revoked_users.add(str(user_id).strip())

    def list_demo_identities(self):
        """Trả danh sách danh tính demo (bị chặn khi production_mode=True)."""
        if self.production_mode:
            return {"allow_demo_switch": False, "banner": "Chế độ Production — tắt chuyển đổi danh tính demo", "identities": []}
        items = []
        for u in USERS:
            perms = self.effective(u)
            items.append({
                "user_id": u["user_id"],
                "session_id": u["session_id"],
                "display_name": u["display_name"],
                "role": u["role"],
                "teams": list(u["teams"]),
                "domains": list(u["domains"]),
                "active": u["active"],
                "permission_count": len(perms),
            })
        return {
            "allow_demo_switch": True,
            "banner": "Đang sử dụng danh tính mô phỏng OpenMetadata (Chế độ Offline Demo)",
            "identities": items,
        }

    def resolve_session(self, session_id):
        if not session_id:
            return None
        sid = str(session_id).strip()
        if sid in self.revoked_sessions:
            return None
        u = self.users_by_session.get(sid)
        if not u:
            return None
        if u["user_id"] in self.revoked_users:
            return {**u, "active": False, "permissions": []}
        perms = self.effective(u) if u["active"] else []
        return {**u, "permissions": perms, "organization": self.account(u)}

    def domain_in_scope(self, user, domain):
        if not user or not user.get("active"):
            return False
        doms = user.get("domains") or []
        if "*" in doms:
            return True
        if not domain:
            return bool(doms)
        return str(domain).lower() in {str(d).lower() for d in doms}

    def authorize(self, session_id, action, *, domain=None):
        """Kiểm tra quyền chặt chẽ phía backend trên từng request."""
        user = self.resolve_session(session_id)
        if not user:
            return {"allowed": False, "status_code": 401, "reason": "Chưa xác thực phiên làm việc", "user": None}
        if not user["active"]:
            return {"allowed": False, "status_code": 403, "reason": f"Tài khoản {user['user_id']} đã ngừng hoạt động", "user": user}
        perms = user["permissions"]
        if action not in perms:
            return {
                "allowed": False,
                "status_code": 403,
                "reason": f"Vai trò {user['role']} không có quyền thực hiện '{action}'",
                "user": user,
            }
        if domain is not None and not self.domain_in_scope(user, domain):
            return {
                "allowed": False,
                "status_code": 403,
                "reason": f"Tài khoản {user['user_id']} không có phạm vi trên domain '{domain}'",
                "user": user,
            }
        return {"allowed": True, "status_code": 200, "reason": "OK", "user": user}

    def get_navigation_for_user(self, user):
        """Sinh menu điều hướng theo quyền (chỉ để tối ưu UX, KHÔNG thay thế kiểm quyền backend)."""
        if not user or not user.get("active"):
            return []
        perms = set(user.get("permissions") or [])
        return [
            {k: v for k, v in item.items() if k != "required_perm"}
            for item in NAV_GROUPS
            if item["required_perm"] in perms
        ]

    def can_user_receive_assignment(self, assignee_id, assignee_type, domain):
        """Xác minh người/đội nhận giao việc tồn tại, đang hoạt động và có phạm vi domain hợp lệ."""
        if assignee_type == "team":
            t = self.teams_by_id.get(assignee_id)
            if not t:
                return False, f"Không tìm thấy đội {assignee_id}"
            if domain and t["domain"] != domain:
                # Cho phép chuyển giao giữa hai team hợp lệ nếu cả hai đều tồn tại trong catalog
                return True, "OK (Chuyển giao liên đội)"
            return True, "OK"
        u = self.users_by_id.get(assignee_id)
        if not u:
            return False, f"Không tìm thấy người dùng {assignee_id}"
        if not u["active"]:
            return False, f"Người dùng {assignee_id} đã ngừng hoạt động"
        if not self.domain_in_scope(u, domain):
            return False, f"Người dùng {assignee_id} không thuộc phạm vi domain '{domain}'"
        if "claim_incident" not in self.effective(u) and "approve_plan" not in self.effective(u):
            return False, f"Vai trò {u['role']} không được nhận xử lý sự cố"
        return True, "OK"

    def permission_matrix(self):
        return {role: sorted(perms) for role, perms in ROLE_PERMISSIONS.items()}
