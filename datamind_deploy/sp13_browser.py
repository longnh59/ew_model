"""Browser contract on an isolated lab workspace. No provider credentials."""
import tempfile
import threading
from pathlib import Path
from playwright.sync_api import sync_playwright
import om_workspace_server as server
from om_spm05_service import SPM05OperatorService


def check(browser, base, width, height):
    page = browser.new_page(viewport={"width": width, "height": height})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("response", lambda r: errors.append(r.status) if r.status >= 400 and "/api/" in r.url else None)
    page.on("requestfailed", lambda r: errors.append(r.failure) if "/api/" in r.url else None)
    page.goto(base + "/#/incident/INC-003")
    page.locator("#skipDemo").click()
    page.locator("#btnToggleAiPanel").click()  # chưa có mô hình thì ngăn AI đóng sẵn
    page.locator("#aiUnconfiguredState").wait_for()
    assert page.locator("#btnAiSend").is_disabled()
    assert page.locator("#aiChatHistory .ai-msg-assistant").count() == 0
    assert "Nguồn đối tác gửi bản ghi thiếu" not in page.locator("body").inner_text()
    assert page.locator("#btnCtaSetupAi").bounding_box()["y"] < height
    page.screenshot(path=f"sp13-{width}.png")
    # Measure independent scrolling with a blank spacer, without inserting fake answers.
    history = page.locator("#aiChatHistory")
    history.evaluate("""el => {
        const spacer = document.createElement('div');
        spacer.style.flex = '0 0 2000px';
        el.appendChild(spacer);
    }""")
    history.scroll_into_view_if_needed()
    history.hover()
    before = page.evaluate("window.scrollY")
    page.mouse.wheel(0, 300)
    page.wait_for_function("document.querySelector('#aiChatHistory').scrollTop > 0")
    assert page.evaluate("window.scrollY") == before
    page.locator("#btnAiOpenSettings").click()
    page.locator("#btnAddPersonalAi").click()
    choices = page.locator("#aiConnProvider option").evaluate_all("nodes => nodes.map(n => n.value)")
    assert {"ollama", "openai", "vllm"}.issubset(choices)
    assert page.locator("#aiConnProvider optgroup").count() == 4
    page.locator("#aiConnProvider").select_option("litellm")
    endpoint = page.locator("#aiConnEndpoint")
    endpoint.fill("https://example.test/v1/chat/completions")
    page.locator("#aiRequestHost").wait_for()
    assert page.locator("#btnSavePersonalAiConn").is_disabled()
    assert "GET https://example.test/v1/models" in page.locator("#aiRoutes").inner_text()
    endpoint.fill("http://127.0.0.1:4000/v1/chat/completions")
    page.locator("#btnSavePersonalAiConn:enabled").wait_for()
    assert "POST http://127.0.0.1:4000/v1/chat/completions" in page.locator("#aiRoutes").inner_text()
    assert page.locator("#aiRequestHost").is_hidden()
    page.screenshot(path=f"sp13-sp15-{width}.png")
    assert not errors, errors
    print(width, height, "PASS", len(choices), "provider options")
    page.close()


def check_operator_workspace(browser, base):
    for width in (1366, 1024, 390):
        page = browser.new_page(viewport={"width": width, "height": 844})
        page.set_default_timeout(8000)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        try:
            page.goto(base + "/#/my_workspace")
            page.locator("#skipDemo").click()
            page.locator(".ws-queue").wait_for()
            assert page.evaluate("""async () => {
                const faces = await document.fonts.load('600 16px Inter', 'Cảnh báo dữ liệu');
                return faces.length > 0 && faces.every(f => f.status === 'loaded') &&
                    getComputedStyle(document.querySelector('h1')).fontFamily.startsWith('Inter');
            }""")
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), width
            assert page.locator(".ws-queue .table-wrap").evaluate(
                "el => el.scrollWidth <= el.clientWidth + 1"
            ), f"Clipped actions at {width}px"
            if width == 390:
                assert page.locator(".ws-link").first.bounding_box()["width"] > 260
            page.screenshot(path=f"sp13-work-{width}.png", full_page=True)
            if width == 390:
                page.locator("#btnCollapseSidebar").click()
                page.locator('[data-nav-id="sources"]').wait_for()
                page.keyboard.press("Escape")
                assert not page.locator("#sidebarNav").is_visible()
            page.locator('[data-ws-saved="p1_urgent"]').click()
            page.locator("#wsPri").wait_for()
            assert page.locator("#wsPri").input_value() == "P1"
            page.locator("#wsSearch").fill("INC-003")
            page.locator("#wsSearch").press("Enter")
            page.locator('.ws-link[data-open-incident="INC-003"]').wait_for()
            assert page.locator(".ws-link").count() == 1
            page.locator("#btnThemeToggle").click()
            page.locator('html[data-theme="dark"]').wait_for()
            page.screenshot(path=f"sp13-work-dark-{width}.png", animations="disabled")
            if width <= 1100:
                page.locator("#btnCollapseSidebar").click()
            page.locator('[data-nav-id="sources"]').click()
            page.locator("#sourceAccess").wait_for()
            assert page.locator("#newDatabase").count() == 0
            assert not errors, errors
            print(f"Operator workspace PASS {width}px")
        finally:
            page.close()


def check_sources(browser, base, tmp):
    import sqlite3
    from contextlib import closing
    import secrets

    source = Path(tmp) / "read_only.db"
    table = "orders_" + secrets.token_hex(4)
    with closing(sqlite3.connect(source)) as con:
        con.execute(f"CREATE TABLE {table}(order_id INTEGER)")
        con.commit()
    page = browser.new_page(viewport={"width": 1366, "height": 768})
    page.set_default_timeout(10000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("response", lambda r: errors.append(r.status) if r.status >= 400 and "/api/" in r.url else None)
    page.goto(base + "/#/sources")
    page.locator("#skipDemo").click()
    page.locator("#sourceAccess").wait_for()
    assert page.locator("#newDatabase").count() == 0
    assert page.locator("[data-db-monitor]").count() > 0
    page.locator("#identitySelect").select_option("sess-admin-sys")
    page.locator('.nav-group > summary').wait_for()
    assert not page.locator('[data-nav-id="governance"]').is_visible()  # nhóm Quản trị thu gọn mặc định
    page.locator('[data-nav-id="sources"]').click()
    page.locator("#newDatabase").click()
    page.locator("#dbType").select_option("postgresql")
    assert page.locator("#dbPort").input_value() == "5432"
    assert page.locator("#dbUser").is_visible()
    page.screenshot(path="sp13-sp16-postgres.png", full_page=True)
    page.locator("#dbType").select_option("duckdb")
    assert page.locator("#dbRemote").is_hidden()
    page.locator("#dbType").select_option("sqlite")
    page.locator("#dbName").fill("SP16 Source")
    page.locator("#dbPath").fill(str(source))
    with page.expect_response("**/config/databases") as saved:  # lưu thường không hỏi lại (RULE-02)
        page.locator("#btnAddDbConn").click()
    assert saved.value.status == 201
    cid = saved.value.json()["connection"]["conn_id"]
    row = page.get_by_role("row").filter(has_text="SP16 Source")
    row.wait_for()
    test = page.locator(f'[data-db-test="{cid}"]')
    if not test.is_visible():
        row.locator("summary, [data-menu-toggle]").first.click()
    with page.expect_response("**/databases/*/probe") as tested:
        test.click()
    assert tested.value.json()["ok"]
    page.locator('[data-probe-result="ok"]').wait_for()
    page.keyboard.press("Escape")
    disc = page.locator(f'[data-db-disc="{cid}"]')
    if not disc.is_visible():
        row.locator("summary, [data-menu-toggle]").first.click()
    disc.click()
    page.locator(".modal-box").get_by_text(table).first.wait_for()
    page.keyboard.press("Escape")
    page.screenshot(path="sp13-sp16-sources.png", full_page=True)
    page.locator(f'[data-db-monitor="{cid}"]').click()
    assert page.locator("#wizConn").input_value() == cid
    page.locator("#openSources").click()
    page.locator("#newDatabase").wait_for()
    page.locator("#identitySelect").select_option("sess-ops-core")
    page.locator('[data-nav-id="my_workspace"][aria-current="page"]').wait_for()
    page.locator('[data-nav-id="sources"]').click()
    page.locator("#sourceAccess").wait_for()
    assert page.locator("#newDatabase").count() == 0
    assert not errors, errors
    print("SP16 PASS: three roles, SQLite registration, query, discovery and monitor selection")
    page.close()


def check_sp17_sp18_playwright(browser, base, tmp, svc):
    """SP-18.3 Playwright trực tiếp với browser context độc lập theo từng vai trò (Admin/DE/Owner/Ops/Manager).
    - Flow 1 (dữ liệu CÒN LỖI): khẳng định chính xác FAILED (1/2), Owner verify bị chặn HTTP 400.
    - Flow 2 (dữ liệu ĐÃ PHỤC HỒI + External Reconcile): NEEDS_RECONCILE (0/3) -> WAITING_MANUAL (1/3)
      -> COMPLETED (3/3) -> Owner kiểm chứng VERIFIED (HTTP 200).
    """
    def _new_role_page(session_id):
        ctx = browser.new_context(viewport={"width": 1366, "height": 820})
        page = ctx.new_page()
        page.set_default_timeout(12000)
        errs = []
        page.on("pageerror", lambda e: errs.append(str(e)))
        page.on("response", lambda r: errs.append(f"{r.status} {r.url}") if r.status >= 500 and "/api/" in r.url else None)
        page.goto(base + "/")
        page.evaluate("sid => sessionStorage.setItem('spm05_session', sid)", session_id)
        page.reload()
        page.locator("#systemBuildInfo").wait_for()
        return ctx, page, errs

    # 1. Admin: Kiểm tra systemBuildInfo & SP-17 /#/sources (Escape đóng form + không cắt nút ở 1366x820)
    c_adm, p_adm, e_adm = _new_role_page("sess-admin-sys")
    try:
        sys_txt = p_adm.locator("#systemBuildInfo").inner_text()
        assert "SP-18.3" in sys_txt and "DEMO" in sys_txt, sys_txt
        p_adm.locator('.nav-group > summary').click()
        p_adm.locator('[data-nav-id="governance"]').click()
        p_adm.locator('[data-gov-tab="om"]').click()
        p_adm.locator("#btnOmPreflight").click()
        p_adm.locator("#omTestOutput").get_by_text("Chưa cấu hình địa chỉ OpenMetadata.").wait_for()
        p_adm.screenshot(path="sp13-om-pilot.png", full_page=True)
        p_adm.goto(base + "/#/sources")
        p_adm.locator("#newDatabase").click()
        p_adm.locator("#dbName").wait_for()
        p_adm.keyboard.press("Escape")
        assert p_adm.locator("#dbName").count() == 0 or p_adm.locator("#dbName").is_hidden()
        tbl_wrap = p_adm.locator(".sources-table").first
        if tbl_wrap.count() > 0:
            box = tbl_wrap.bounding_box()
            assert box and box["x"] + box["width"] <= 1366 + 4, box
        p_adm.screenshot(path="sp13-sp18-2-sources.png", full_page=True)
        assert not e_adm, e_adm
    finally:
        c_adm.close()

    # 2. Read-only Manager: Không thấy nút ghi nguồn
    c_vw, p_vw, e_vw = _new_role_page("sess-mgr-exec")
    try:
        p_vw.goto(base + "/#/sources")
        p_vw.locator("#sourceAccess").wait_for()
        assert p_vw.locator("#newDatabase").count() == 0
        assert not e_vw, e_vw
    finally:
        c_vw.close()

    def _open_ai_tab(page):
        page.locator('[data-switch-tab="ai"]').click()
        page.locator('[data-switch-tab="ai"][aria-selected="true"]').wait_for()

    # 3. Full E2E workflow trên các browser context tách biệt hoàn toàn:
    # DE lập -> Owner từ chối -> DE sửa v2 -> Owner duyệt -> Ops chạy -> WAITING_MANUAL (0/2)
    # -> Ops xác nhận manual -> Agent tự resume bước 2 (2/2) -> kiểm chứng toast không che nút Hủy!
    c_de, p_de, e_de = _new_role_page("sess-de-bank")
    c_own, p_own, e_own = _new_role_page("sess-own-bank")
    c_ops, p_ops, e_ops = _new_role_page("sess-ops-core")
    try:
        p_de.goto(base + "/#/incident/INC-003")
        _open_ai_tab(p_de)

        p_de.locator("#btnTabNewPlan").click()
        p_de.locator("#planTitle").fill("PW SP18.2 Resume Plan")
        # Biểu mẫu điền sẵn hai bước: việc làm tay rồi đo lại
        steps_de = p_de.locator("#planSteps [data-step]")
        assert [steps_de.nth(i).locator("[data-step-kind]").input_value() for i in range(steps_de.count())] == ["manual_review", "remeasure_monitor_period"]
        p_de.locator("#btnSavePlan").click()  # bước chưa có mô tả thì chưa lưu và chỉ rõ chỗ thiếu
        p_de.locator('[data-err="steps"]').get_by_text("Ghi việc cần làm").wait_for()
        steps_de.nth(0).locator("[data-step-label]").fill("Chờ xác nhận thủ công bước 1")
        p_de.locator("#planRollback").fill("Giữ nguyên dữ liệu nguồn")
        p_de.locator("#btnSavePlan").click()

        card_de = p_de.locator("[data-plan-card]").filter(has_text="PW SP18.2 Resume Plan")
        card_de.wait_for()
        plan_id = card_de.get_attribute("data-plan-id")
        assert plan_id
        card_de.locator('[data-plan-act="submit"]').click()
        p_de.locator(f'[data-plan-card="{plan_id}"][data-plan-state="PENDING_APPROVAL"]').wait_for()
        assert "Chờ phê duyệt" in p_de.locator(f'[data-plan-card="{plan_id}"] [data-status="PENDING_APPROVAL"]').inner_text()

        # Owner từ chối v1
        p_own.goto(base + "/#/incident/INC-003")
        _open_ai_tab(p_own)
        card_own = p_own.locator(f'[data-plan-card="{plan_id}"]')
        card_own.locator('[data-plan-act="reject"]').click()
        p_own.locator("#rejReason").fill("Cần ghi rõ điều kiện dừng")
        p_own.locator("#btnConfirmRej").click()
        p_own.locator(f'[data-plan-card="{plan_id}"][data-plan-state="REJECTED"]').wait_for()
        assert "Đã từ chối" in card_own.locator('[data-status="REJECTED"]').inner_text()

        # DE chỉnh sửa v2 giữ 2 bước: manual_review + remeasure_monitor_period
        p_de.reload()
        _open_ai_tab(p_de)
        p_de.locator(f'[data-plan-card="{plan_id}"] [data-plan-edit]').click()
        p_de.locator("#planSteps [data-step]").nth(1).wait_for()
        p_de.locator("#planStop").fill("Dừng nếu nguồn mất kết nối hoặc lệch ngưỡng")
        p_de.locator("#btnSubmitPlan").click()
        p_de.locator(f'[data-plan-card="{plan_id}"][data-plan-version="2"][data-plan-state="PENDING_APPROVAL"]').wait_for()

        # Owner phê duyệt v2
        p_own.reload()
        _open_ai_tab(p_own)
        p_own.locator(f'[data-plan-card="{plan_id}"] [data-plan-act="approve"]').click()
        p_own.locator(f'[data-plan-card="{plan_id}"][data-plan-state="APPROVED"]').wait_for()
        assert "Đã phê duyệt" in p_own.locator(f'[data-plan-card="{plan_id}"] [data-status="APPROVED"]').inner_text()

        # Ops chạy Dry-Run -> SIMULATED
        p_ops.goto(base + "/#/incident/INC-003")
        _open_ai_tab(p_ops)
        p_ops.locator(f'[data-plan-card="{plan_id}"] [data-plan-act="simulate"]').click()
        p_ops.locator(f'[data-plan-card="{plan_id}"][data-plan-state="SIMULATED"]').wait_for()

        # Ops chạy tác vụ thật -> WAITING_MANUAL (0/2, S1 awaiting, S2 pending, KHÔNG báo Hoàn thành!)
        p_ops.locator(f'[data-plan-card="{plan_id}"] [data-plan-execute]').click()
        with p_ops.expect_response(lambda r: r.url.endswith(f"/plans/{plan_id}/execute")) as ex1_resp, \
                p_ops.expect_response(lambda r: r.url.endswith("/api/v2/incidents/INC-003") and r.request.method == "GET"):
            p_ops.locator("[data-confirm-ok]").click()
        assert ex1_resp.value.status == 200, ex1_resp.value.status
        p_ops.locator(f'[data-plan-card="{plan_id}"] [data-plan-detail]').click()
        run_card = p_ops.locator("[data-run-status='WAITING_MANUAL']").first
        run_card.wait_for()
        run_id = run_card.get_attribute("data-run-id")
        assert "Chờ xác nhận thủ công" in run_card.locator('[data-status="WAITING_MANUAL"]').inner_text()
        assert "0/2" in run_card.locator("[data-run-progress]").inner_text()
        assert run_card.locator('[data-step-id="S1"][data-step-status="AWAITING_MANUAL_CONFIRMATION"]').count() == 1
        assert run_card.locator('[data-step-id="S2"][data-step-status="PENDING"]').count() == 1
        assert "Chưa chạy" in run_card.locator('[data-step-id="S2"]').inner_text()
        # Verify toast container is on left and does NOT overlap [data-run-cancel] button
        cancel_box = run_card.locator("[data-run-cancel]").bounding_box()
        toast_box = p_ops.locator(".toast-container").bounding_box() if p_ops.locator(".toast-container").count() > 0 else None
        if cancel_box and toast_box:
            overlap = (
                toast_box["x"] < cancel_box["x"] + cancel_box["width"]
                and toast_box["x"] + toast_box["width"] > cancel_box["x"]
                and toast_box["y"] < cancel_box["y"] + cancel_box["height"]
                and toast_box["y"] + toast_box["height"] > cancel_box["y"]
            )
            assert not overlap, f"Toast overlaps cancel button: toast={toast_box}, cancel={cancel_box}"

        # Ops xác nhận bước thủ công S1 -> Agent TỰ ĐỘNG resume S2 trên dữ liệu CÒN LỖI -> CHÍNH XÁC FAILED (1/2)!
        run_card.locator("[data-run-confirm]").click()
        with p_ops.expect_response(lambda r: r.url.endswith(f"/plan-runs/{run_id}/confirm-manual")) as cm1_resp:
            p_ops.locator("[data-confirm-ok]").click()
        assert cm1_resp.value.status == 200, cm1_resp.value.status
        resumed = p_ops.locator(f'[data-run-id="{run_id}"]')
        resumed.locator('[data-step-id="S1"][data-step-status="MANUAL_CONFIRMED"]').wait_for()
        resumed.locator('[data-step-id="S2"][data-step-status="FAILED"]').wait_for()
        assert resumed.get_attribute("data-run-status") == "FAILED", resumed.inner_text()
        assert resumed.locator("[data-run-progress]").get_attribute("data-run-progress") == "1/2"
        assert "Thất bại" in resumed.locator('[data-status="FAILED"]').first.inner_text()
        p_ops.screenshot(path="sp13-sp18-plans.png", full_page=True)
        print("SP18.3 Flow 1 Ops PASS: exact FAILED (1/2)")

        # Owner thử kiểm chứng kế hoạch khi dữ liệu vẫn FAIL -> HTTP 400, giữ nguyên SIMULATED!
        p_own.reload()
        _open_ai_tab(p_own)
        with p_own.expect_response(lambda r: r.url.endswith(f"/plans/{plan_id}/transition")) as v_fail:
            p_own.locator(f'[data-plan-card="{plan_id}"] [data-plan-act="verify"]').click()
        assert v_fail.value.status == 400, v_fail.value.status
        assert p_own.locator(f'[data-plan-card="{plan_id}"]').get_attribute("data-plan-state") == "SIMULATED"
        print("SP18.3 Flow 1 Owner PASS: verify blocked HTTP 400, stayed SIMULATED")

        # Flow 2 (Dữ liệu ĐÃ PHỤC HỒI + F-104 External Reconcile -> Manual -> Remeasure -> Owner VERIFIED)
        import json as _json
        pw_job_calls = {"n": 0}
        def _pw_ext_handler(_ctx):
            pw_job_calls["n"] += 1
            svc.set_demo_source_state("sess-de-bank", "INC-003", "fully_fixed_pass")
            return {"ok": False, "status": "UNKNOWN_OUTCOME", "external_job_id": "PW-EXT-01", "detail": "Mất phản hồi sau khi job PW-EXT-01 chạy"}
        svc.sp18_plans.register_isolated_job(
            "JOB_PW_RECON",
            description_vi="Job đối soát Playwright SP-18.3",
            handler=_pw_ext_handler,
            reconciler=lambda eid: {"completed": eid == "PW-EXT-01", "detail": "Đối soát PW-EXT-01 hoàn tất"},
            enabled=True,
        )
        cr2 = svc.create_action_plan("sess-de-bank", "INC-003", {
            "title": "PW SP18.3 Reconcile Verified Plan",
            "steps": [
                {"tool_code": "rerun_isolated_registered_job", "params": {"job_code": "JOB_PW_RECON", "partition_date": "2026-12-20"}, "label": "Chạy job cô lập"},
                {"tool_code": "manual_review", "label": "Xác nhận thủ công S2"},
                {"tool_code": "remeasure_monitor_period", "label": "Đo lại PASS S3"},
            ],
            "rollback_plan": "Khôi phục phân vùng cô lập",
            "stop_conditions": "Dừng khi lỗi kết nối",
            "submit_for_approval": True,
        })
        assert cr2["status_code"] == 201, cr2
        pid2 = cr2["plan_id"]

        # Owner duyệt plan 2 trên UI
        p_own.reload()
        _open_ai_tab(p_own)
        p_own.locator(f'[data-plan-card="{pid2}"] [data-plan-act="approve"]').click()
        p_own.locator(f'[data-plan-card="{pid2}"][data-plan-state="APPROVED"]').wait_for()

        # Ops Dry-Run -> SIMULATED -> Thực thi -> NEEDS_RECONCILE (0/3)
        p_ops.reload()
        _open_ai_tab(p_ops)
        p_ops.locator(f'[data-plan-card="{pid2}"] [data-plan-act="simulate"]').click()
        p_ops.locator(f'[data-plan-card="{pid2}"][data-plan-state="SIMULATED"]').wait_for()
        p_ops.locator(f'[data-plan-card="{pid2}"] [data-plan-execute]').click()
        with p_ops.expect_response(lambda r: r.url.endswith(f"/plans/{pid2}/execute")) as ex2_resp, \
                p_ops.expect_response(lambda r: r.url.endswith("/api/v2/incidents/INC-003") and r.request.method == "GET"):
            p_ops.locator("[data-confirm-ok]").click()
        assert ex2_resp.value.status == 200, ex2_resp.value.status
        p_ops.locator(f'[data-plan-card="{pid2}"] [data-plan-detail]').click()
        rec_card = p_ops.locator("[data-run-status='NEEDS_RECONCILE']").first
        rec_card.wait_for()
        run_id2 = rec_card.get_attribute("data-run-id")
        assert rec_card.locator("[data-run-progress]").get_attribute("data-run-progress") == "0/3"
        assert rec_card.locator('[data-step-id="S1"][data-step-status="NEEDS_RECONCILE"]').count() == 1
        assert rec_card.locator('[data-step-id="S2"][data-step-status="PENDING"]').count() == 1
        assert rec_card.locator('[data-step-id="S3"][data-step-status="PENDING"]').count() == 1

        # Ops bấm Đối soát S1 -> PHẢI dừng WAITING_MANUAL (1/3), KHÔNG được COMPLETED!
        rec_card.locator('[data-run-reconcile][data-step-id="S1"]').click()
        with p_ops.expect_response(lambda r: r.url.endswith(f"/plan-runs/{run_id2}/reconcile")) as rec2_resp:
            p_ops.locator("[data-confirm-ok]").click()
        assert rec2_resp.value.status == 200, rec2_resp.value.status
        after_rec = p_ops.locator(f'[data-run-id="{run_id2}"]')
        after_rec.locator('[data-step-id="S1"][data-step-status="EXECUTED"]').wait_for()
        assert after_rec.get_attribute("data-run-status") == "WAITING_MANUAL", after_rec.inner_text()
        assert after_rec.locator("[data-run-progress]").get_attribute("data-run-progress") == "1/3"
        assert after_rec.locator('[data-step-id="S2"][data-step-status="AWAITING_MANUAL_CONFIRMATION"]').count() == 1
        assert after_rec.locator('[data-step-id="S3"][data-step-status="PENDING"]').count() == 1
        print("SP18.3 Flow 2 reconcile PASS: NEEDS_RECONCILE(0/3) -> WAITING_MANUAL(1/3)")

        # Ops xác nhận S2 -> Agent tự chạy S3 -> CHÍNH XÁC COMPLETED (3/3), handler gọi đúng 1 lần!
        after_rec.locator('[data-run-confirm][data-step-id="S2"]').click()
        with p_ops.expect_response(lambda r: r.url.endswith(f"/plan-runs/{run_id2}/confirm-manual")) as cm2_resp:
            p_ops.locator("[data-confirm-ok]").click()
        assert cm2_resp.value.status == 200, cm2_resp.value.status
        done_card = p_ops.locator(f'[data-run-id="{run_id2}"]')
        done_card.locator('[data-step-id="S3"][data-step-status="EXECUTED"]').wait_for()
        assert done_card.get_attribute("data-run-status") == "COMPLETED", done_card.inner_text()
        assert done_card.locator("[data-run-progress]").get_attribute("data-run-progress") == "3/3"
        assert done_card.locator('[data-step-id="S1"][data-step-status="EXECUTED"]').count() == 1
        assert done_card.locator('[data-step-id="S2"][data-step-status="MANUAL_CONFIRMED"]').count() == 1
        assert pw_job_calls["n"] == 1, pw_job_calls
        print("SP18.3 Flow 2 confirm PASS: COMPLETED (3/3), handler called once")

        # Owner kiểm chứng khi chưa xác minh downstream -> HTTP 400 DOWNSTREAM_UNRESOLVED
        p_own.reload()
        _open_ai_tab(p_own)
        with p_own.expect_response(lambda r: r.url.endswith(f"/plans/{pid2}/transition")) as v_dn:
            p_own.locator(f'[data-plan-card="{pid2}"] [data-plan-act="verify"]').click()
        assert v_dn.value.status == 400 and v_dn.value.json().get("error_code") == "DOWNSTREAM_UNRESOLVED"

        # Xác nhận đủ downstream trên INC-003 -> Owner kiểm chứng -> HTTP 200 VERIFIED ("Đã xác minh")!
        inc3 = svc.get_incident_detail("sess-own-bank", "INC-003")["incident"]
        dns3 = [d["fqn"] for d in inc3["downstreams"]]
        with svc._lock:
            svc.con.execute("UPDATE spm05_incident SET verified_downstreams_json=? WHERE incident_id='INC-003'", (_json.dumps(dns3),))
            svc.con.commit()
        with p_own.expect_response(lambda r: r.url.endswith(f"/plans/{pid2}/transition")) as v_ok:
            p_own.locator(f'[data-plan-card="{pid2}"] [data-plan-act="verify"]').click()
        assert v_ok.value.status == 200, v_ok.value.status
        p_own.locator(f'[data-plan-card="{pid2}"][data-plan-state="VERIFIED"]').wait_for()
        assert "Đã xác minh" in p_own.locator(f'[data-plan-card="{pid2}"] [data-status="VERIFIED"]').inner_text()
        p_own.screenshot(path="sp13-sp18-3-reconcile-verified.png", full_page=True)
        assert not (e_de or e_own or e_ops), (e_de, e_own, e_ops)
        print("SP18.3 Playwright PASS: Flow 1 exact FAILED(1/2) & Owner blocked 400; Flow 2 NEEDS_RECONCILE(0/3) -> WAITING_MANUAL(1/3) -> COMPLETED(3/3) -> Owner VERIFIED(200)")
    finally:
        c_de.close()
        c_own.close()
        c_ops.close()


def check_account_access(browser, base):
    page = browser.new_page(viewport={"width": 1366, "height": 820})
    page.set_default_timeout(9000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(base + "/")
    page.locator("#skipDemo").wait_for()
    assert not page.locator("#appShell").is_visible()
    page.screenshot(path="sp13-login.png")
    page.locator("#loginUser").select_option("sess-admin-sys")
    page.locator("#loginDemo").click()
    page.locator('.nav-group > summary').click()
    page.locator('[data-nav-id="governance"]').click()
    page.locator('[data-gov-tab="iam"]').click()
    for tab in ["units","groups","roles","iam"]:
        page.locator(f'[data-gov-tab="{tab}"][aria-pressed]').click()
        page.locator(f'[data-gov-tab="{tab}"][aria-pressed="true"]').wait_for()
    page.locator('[data-account="usr_de_bank"]').click()
    assert page.locator("#unit").input_value() == "banking"
    assert page.locator("#group").input_value() == "DE"
    page.locator('[value="claim_incident"]').uncheck()
    page.locator('[value="view_monitors"]').uncheck()
    page.evaluate("window.scrollTo(0,0)")
    page.screenshot(path="sp13-access.png", full_page=True)
    page.locator("#accessEditor button[type=submit]").click()
    page.locator("[data-confirm-ok]").click()
    page.locator('[data-account="usr_de_bank"]').filter(has_text="Đã giới hạn").wait_for()
    page.locator("#btnUserAvatar").click()
    page.locator("#signOut").click()
    page.locator("#skipDemo").click()
    page.locator(".ws-queue").wait_for()
    assert page.locator("[data-quick-claim]").count() == 0
    assert page.locator('[data-nav-id="monitor_config"]').count() == 0
    page.goto(base + "/#/governance")
    page.wait_for_url("**/#/my_workspace")
    assert not errors, errors
    page.close()


def check_sp21_playwright(browser, base, svc):
    """SP-21.7 Playwright E2E: Khám phá dữ liệu, Quản trị 5 tab OM, Vì sao có quyền?, A03 thu hồi nhóm live, A09 đổi TK, 4 viewport."""
    import os as _os
    out_dir = Path(".")
    # 1. Admin: nạp fixture hợp đồng mẫu (demo), kiểm tra 5 tab OM + Vì sao có quyền?
    p_adm = browser.new_page(viewport={"width": 1366, "height": 768})
    errs = []
    p_adm.on("pageerror", lambda e: errs.append(str(e)))
    p_adm.goto(base + "/#/governance")
    p_adm.locator("#loginUser").select_option("sess-admin-sys")
    p_adm.locator("#loginDemo").click()
    p_adm.locator('#sidebarNav [data-gov-tab="iam"]').click()
    p_adm.locator('[data-gov-tab="org_tree"]').wait_for()
    p_adm.locator('[data-gov-tab="org_tree"]').click()
    p_adm.locator("[data-sp21-governance]").wait_for()
    if p_adm.locator("[data-load-sp21-demo]").count() > 0:
        with p_adm.expect_response(lambda r: r.url.endswith("/api/v2/governance/om-contract-sync")):
            p_adm.locator("[data-load-sp21-demo]").click()
        p_adm.locator("text=BusinessUnit").first.wait_for()
    p_adm.screenshot(path=str(out_dir / "sp13-sp21-gov-org-tree-1366.png"), full_page=True)
    for t in ("om_users", "om_roles", "om_policies", "why_access"):
        p_adm.locator(f'[data-gov-tab="{t}"]').click()
        p_adm.locator(f'[data-gov-tab="{t}"].active').wait_for()
    p_adm.locator("[data-why-action]").select_option("view_raw_rows")
    with p_adm.expect_response(lambda r: r.url.endswith("/api/v2/governance/permission-check")):
        p_adm.locator("[data-why-submit]").click()
    p_adm.locator("[data-why-card]").wait_for()
    assert "RAW_ROW_ACCESS_FORBIDDEN" in p_adm.locator("[data-why-card]").inner_text()
    p_adm.screenshot(path=str(out_dir / "sp13-sp21-gov-why-access-1366.png"), full_page=True)

    # 2. Khám phá dữ liệu: search + filter + 4-tab Asset Detail + back preserves filter
    p_adm.goto(base + "/#/data_health")
    p_adm.locator('[data-health-mode="explore"]').click()
    p_adm.locator("[data-sp21-explore]").wait_for()
    with p_adm.expect_response(lambda r: "/api/v2/explore/assets" in r.url and "domain=banking" in r.url):
        p_adm.locator("[data-explore-domain]").select_option("banking")
    p_adm.locator('.explore-results [data-open-asset="dwh.banking.raw_banking_t02"]').wait_for()
    p_adm.screenshot(path=str(out_dir / "sp13-sp21-explore-1366.png"), full_page=True)
    p_adm.locator('.explore-results [data-open-asset="dwh.banking.raw_banking_t02"]').first.click()
    p_adm.locator("[data-asset-detail-tabs]").wait_for()
    for at in ("quality", "impact", "incidents", "overview"):
        p_adm.locator(f'[data-asset-tab="{at}"]').click()
        p_adm.locator(f'[data-asset-tab="{at}"].active').wait_for()
    p_adm.locator("[data-back-health]").click()
    p_adm.locator("[data-sp21-explore]").wait_for()
    assert p_adm.locator("[data-explore-domain]").input_value() == "banking"

    # 3. 4 viewport checks (390, 1024, 1366, 1920) — zero horizontal overflow
    for vw, vh in ((390, 844), (1024, 768), (1366, 768), (1920, 1080)):
        p_adm.set_viewport_size({"width": vw, "height": vh})
        p_adm.wait_for_timeout(150)
        ov = p_adm.evaluate("document.documentElement.scrollWidth - window.innerWidth")
        assert ov <= 2, f"Horizontal overflow {ov}px at {vw}x{vh} on Explore"
        if vw == 390:
            p_adm.screenshot(path=str(out_dir / "sp13-sp21-explore-390.png"), full_page=True)
    assert not errs, errs
    p_adm.close()

    # 4. A03 live group revocation while session open
    t1_id = svc.fixture["assets"]["dwh.banking.raw_banking_t02"]["asset_id"]
    svc.sp21.org.assign_user_to_teams("usr_de_bank", ["om-team-grp-de"])
    svc.sp21.pdp.add_policy_rule(
        policy_id="POL-PW-A03", policy_name="Allow via Group DE",
        source_type="SIMULATED_OFFLINE", subject_type="TEAM", subject_id="om-team-grp-de",
        resource_scope_type="asset_id", resource_scope_id=t1_id,
        ew_actions=["view_asset"], effect="ALLOW", require_explicit_allow=True,
    )
    p_de = browser.new_page(viewport={"width": 1366, "height": 768})
    try:
        p_de.goto(base + "/#/asset/dwh.banking.raw_banking_t02")
        p_de.locator("#skipDemo").click()
        p_de.locator("[data-asset-detail-tabs]").wait_for()
        svc.sp21.org.assign_user_to_teams("usr_de_bank", [])
        with p_de.expect_response(lambda r: "/api/v2/assets/" in r.url) as revoked_resp:
            p_de.reload()
        assert revoked_resp.value.status == 403, f"Expected 403 after A03 revoke, got {revoked_resp.value.status}"
    finally:
        svc.sp21.pdp.remove_policy_rule("POL-PW-A03")
        p_de.close()

    # 5. A09 account switch -> previous incident URL denied
    p_sw = browser.new_page(viewport={"width": 1366, "height": 768})
    try:
        p_sw.goto(base + "/#/incident/INC-003")
        p_sw.locator("#loginUser").select_option("sess-de-ecom")
        with p_sw.expect_response(lambda r: "/api/v2/incidents/INC-003" in r.url) as deny_resp:
            p_sw.locator("#loginDemo").click()
        assert deny_resp.value.status == 403, f"Expected 403 for cross-domain old URL, got {deny_resp.value.status}"
    finally:
        p_sw.close()
    print("SP21 Playwright PASS: Explore + 5 OM Governance Tabs + Why Access + 4 Viewports + A03 + A09")

    # 6. SP-21.1 multi-role checks: non-admin 403 inspecting others + reused-FQN B shows 0 incidents/monitors
    p_non = browser.new_page(viewport={"width": 1366, "height": 768})
    try:
        p_non.goto(base + "/")
        p_non.locator("#loginUser").select_option("sess-de-bank")
        p_non.locator("#loginDemo").click()
        p_non.locator("#systemBuildInfo").wait_for()
        other_res = p_non.evaluate("""async () => {
            const r = await fetch('/api/v2/governance/permission-check', {
                method: 'POST',
                headers: {'Content-Type': 'application/json', 'Authorization': 'Bearer sess-de-bank'},
                body: JSON.stringify({target_user_id: 'usr_admin_sys', asset_id: 'dwh.banking.raw_banking_t02', action: 'view_asset'})
            });
            return {status: r.status, body: await r.json()};
        }""")
        assert other_res["status"] == 403, other_res
        assert other_res["body"].get("error_code") == "FORBIDDEN_INSPECT_OTHER_SUBJECT", other_res
    finally:
        p_non.close()

    # Reused-FQN UI check (F-104): create table A (with monitor + incident) -> rename A & create B reusing old FQN -> delete A
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    import json as _json
    import urllib.parse as _up
    import openmetadata_adapter as _om
    reused_fqn = "pw_f104.db.sch.orders"
    om_st = {"tables": [{"id": "pw-a", "name": "orders", "fullyQualifiedName": reused_fqn, "domains": [{"name": "banking"}], "owners": []}]}
    class _OMH(BaseHTTPRequestHandler):
        def log_message(self, *_a): pass
        def do_GET(self):
            p = _up.urlparse(self.path).path
            if p == "/api/v1/system/version":
                b = {"version": "2.1.0"}
            elif p == "/api/v1/tables":
                b = {"data": om_st["tables"], "paging": {}}
            else:
                b = {"data": [], "paging": {}}
            raw = _json.dumps(b).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
    om_srv = ThreadingHTTPServer(("127.0.0.1", 0), _OMH)
    om_th = threading.Thread(target=om_srv.serve_forever, daemon=True)
    om_th.start()
    try:
        ad_pw = _om.OpenMetadataAdapter(base_url=f"http://127.0.0.1:{om_srv.server_port}", jwt_token="pw-loop")
        svc.sp21.catalog.sync_from_adapter(ad_pw, om_instance="pw-f104", mode="full")
        a_aid = "pw-f104:table:pw-a"
        with svc._lock:
            now_s = svc.clock.now().isoformat()
            svc.con.execute(
                "INSERT INTO spm05_monitor("
                "monitor_id,alert_code,dq_code,name_vi,asset_fqn,asset_id,domain,detector,mode,tier,"
                "config_json,version,history_json,created_by,updated_at"
                ") VALUES('MON-PW-F104','LW01','LW01','PW F104 Monitor',?,?,'banking','rule_based','ACTIVE',1,'{}',1,'[]','usr_admin_sys',?)",
                (reused_fqn, a_aid, now_s),
            )
            svc.con.execute(
                "INSERT INTO spm05_incident("
                "incident_id,title,description_vi,asset_fqn,asset_name,asset_id,domain,dq_code,dq_dimension,"
                "monitor_id,metric,priority,severity,tier,incident_status,assignment_status,approval_status,"
                "notification_status,recovery_status,om_sync_status,is_root,detection_method,detection_type,"
                "confidence,provenance,detected_at,sla_deadline_at,sla_minutes_left,overdue,"
                "original_evidence_json,downstream_json,verified_downstreams_json,root_causes_json,"
                "version,escalation_history_json,occurrences_json"
                ") VALUES("
                "'INC-PW-F104','PW F104 Leak Check','Kiểm thử cô lập asset_id',?,'orders',?,'banking','LW01','completeness',"
                "'MON-PW-F104','row_count','P1','HIGH',1,'NEW','UNASSIGNED','NONE','QUEUED','STILL_FAILING','PENDING',1,"
                "'rule_based','anomaly','HIGH','TEST',?,?,30,0,'{}','[]','[]','[]',1,'[]','[]'"
                ")",
                (reused_fqn, a_aid, now_s, now_s),
            )
            svc.con.commit()
        om_st["tables"] = [
            {"id": "pw-b", "name": "orders", "fullyQualifiedName": reused_fqn, "domains": [{"name": "banking"}], "owners": []},
        ]
        svc.sp21.catalog.sync_from_adapter(ad_pw, om_instance="pw-f104", mode="full")
        b_aid = "pw-f104:table:pw-b"
        p_f104 = browser.new_page(viewport={"width": 1366, "height": 768})
        try:
            p_f104.goto(base + "/#/data_health")
            p_f104.locator("#loginUser").select_option("sess-admin-sys")
            p_f104.locator("#loginDemo").click()
            p_f104.locator('[data-health-mode="explore"]').click()
            p_f104.locator("[data-sp21-explore]").wait_for()
            p_f104.locator(f'.explore-results [data-open-asset-id="{b_aid}"]').wait_for()
            p_f104.locator(f'.explore-results [data-open-asset-id="{b_aid}"]').click()
            p_f104.locator("[data-asset-detail-tabs]").wait_for()
            inc_tab_txt = p_f104.locator('[data-asset-tab="incidents"]').inner_text()
            assert "(0)" in inc_tab_txt, f"Reused FQN table B leaked incidents: {inc_tab_txt}"
            p_f104.locator('[data-asset-tab="quality"]').click()
            p_f104.locator('[data-asset-tab="quality"].active').wait_for()
            q_txt = p_f104.locator("#mainView").inner_text()
            assert "Giám sát (0)" in q_txt and "Bảng này chưa có giám sát" in q_txt, q_txt
            p_f104.locator('[data-asset-tab="incidents"]').click()
            p_f104.locator('[data-asset-tab="incidents"].active').wait_for()
            inc_body = p_f104.locator("#mainView").inner_text()
            assert "Bảng này chưa có sự cố nào" in inc_body, inc_body
            print("SP21.1 Playwright PASS: non-admin 403 explain + reused-FQN table B isolated (0 incidents, 0 monitors)")
        finally:
            p_f104.close()
    finally:
        om_srv.shutdown(); om_srv.server_close(); om_th.join(timeout=5)

    # 7. SP-21.2 Playwright check (F-112): 2 OM instances sharing exact FQN & entity ID
    dup_fqn = "pw_dup.dwh.public.payments"
    dup_st = {"tables": [{"id": "pw-dup-99", "name": "payments", "fullyQualifiedName": dup_fqn, "domains": [{"name": "banking"}], "owners": []}]}
    class _OMHDup(BaseHTTPRequestHandler):
        def log_message(self, *_a): pass
        def do_GET(self):
            p = _up.urlparse(self.path).path
            b = {"version": "2.1.0"} if p == "/api/v1/system/version" else ({"data": dup_st["tables"], "paging": {}} if p == "/api/v1/tables" else {"data": [], "paging": {}})
            raw = _json.dumps(b).encode("utf-8")
            self.send_response(200); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw)
    dup_srv = ThreadingHTTPServer(("127.0.0.1", 0), _OMHDup)
    dup_th = threading.Thread(target=dup_srv.serve_forever, daemon=True)
    dup_th.start()
    try:
        ad_dup = _om.OpenMetadataAdapter(base_url=f"http://127.0.0.1:{dup_srv.server_port}", jwt_token="pw-dup")
        svc.sp21.catalog.sync_from_adapter(ad_dup, om_instance="pw-inst-x", mode="full")
        svc.sp21.catalog.sync_from_adapter(ad_dup, om_instance="pw-inst-y", mode="full")
        aid_x = "pw-inst-x:table:pw-dup-99"
        aid_y = "pw-inst-y:table:pw-dup-99"
        p_f112 = browser.new_page(viewport={"width": 1366, "height": 768})
        try:
            p_f112.goto(base + "/#/data_health")
            p_f112.locator("#loginUser").select_option("sess-admin-sys")
            p_f112.locator("#loginDemo").click()
            p_f112.locator('[data-health-mode="explore"]').click()
            p_f112.locator("[data-sp21-explore]").wait_for()
            amb_res = p_f112.evaluate("""async (fqn) => {
                const r = await fetch('/api/v2/assets/' + encodeURIComponent(fqn), {
                    headers: {'Authorization': 'Bearer sess-admin-sys'}
                });
                return {status: r.status, body: await r.json()};
            }""", dup_fqn)
            assert amb_res["status"] == 409 and amb_res["body"].get("error_code") == "AMBIGUOUS_ASSET_FQN", amb_res
            p_f112.locator(f'.explore-results [data-open-asset-id="{aid_x}"]').wait_for()
            p_f112.locator(f'.explore-results [data-open-asset-id="{aid_y}"]').wait_for()
            p_f112.locator(f'.explore-results [data-open-asset-id="{aid_y}"]').click()
            p_f112.locator("[data-asset-detail-tabs]").wait_for()
            assert aid_y in p_f112.locator("#mainView").inner_text()
            print("SP21.2 Playwright PASS: ambiguous bare FQN HTTP 409 + canonical asset_id Explore navigation")
        finally:
            p_f112.close()
    finally:
        dup_srv.shutdown(); dup_srv.server_close(); dup_th.join(timeout=5)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        svc = SPM05OperatorService(db_path=str(Path(tmp) / "ui.db"))
        httpd = server.create_server("127.0.0.1", 0, ui_mode="spm05", spm05_service=svc)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(channel="chrome", headless=True)
                check_account_access(browser, f"http://127.0.0.1:{httpd.server_port}")
                assert svc.set_demo_access("sess-admin-sys",dict(user_id="usr_de_bank",version=1,unit="banking",group="DE",denied=[]))["status_code"] == 200
                for w, h in [(1366, 768), (1920, 1080)]:
                    check(browser, f"http://127.0.0.1:{httpd.server_port}", w, h)
                check_operator_workspace(browser, f"http://127.0.0.1:{httpd.server_port}")
                check_sources(browser, f"http://127.0.0.1:{httpd.server_port}", tmp)
                check_sp17_sp18_playwright(browser, f"http://127.0.0.1:{httpd.server_port}", tmp, svc)
                try:
                    check_sp21_playwright(browser, f"http://127.0.0.1:{httpd.server_port}", svc)
                except Exception as exc:
                    msg = str(exc).replace("\n", " ")[:400]
                    print(f"::error title=sp13-browser failure::{type(exc).__name__}: {msg}")
                    raise
                # SP-14: Kiểm tra chọn cổng tổ chức. Không dùng câu trả lời mẫu làm bằng chứng inference.
                from test_sp06_ux_ai_ops import _MockAIGatewayState, _start_mock_ai_gateway, gw_mod
                state = _MockAIGatewayState()
                gateway, thread = _start_mock_ai_gateway(state)
                try:
                    svc.ai_gateway = gw_mod.InternalAIGatewayAdapter(
                        gateway_url=f"http://127.0.0.1:{gateway.server_port}/v1/diagnose", allowed_hosts="127.0.0.1")
                    page = browser.new_page()
                    page.goto(f"http://127.0.0.1:{httpd.server_port}/#/incident/INC-003")
                    page.locator("#skipDemo").click()
                    page.locator("#aiUnconfiguredState").wait_for()  # có cổng tổ chức thì ngăn AI tự mở
                    assert page.locator("#btnAiSend").is_disabled()
                    page.locator("#aiDrawerConnSelect").select_option("organization_gateway")
                    page.locator("#aiPromptInput").fill("Kiểm tra bằng chứng tổng hợp")
                    with page.expect_response(lambda r: r.url.endswith("/ai-diagnose")) as reply:
                        page.locator("#btnAiSend").click()
                    assert reply.value.status == 200
                    assert len(state.received_payloads) == 1 and state.received_payloads[0]["aggregate_only"]
                    print("SP14 organization gateway loopback PASS")
                    page.close()
                finally:
                    gateway.shutdown()
                    gateway.server_close()
                    thread.join(timeout=5)
                browser.close()
        finally:
            httpd.shutdown()
            httpd.server_close()
            svc.close()
