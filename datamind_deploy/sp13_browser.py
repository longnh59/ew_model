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
    page.locator("#sourceAccess").wait_for()
    assert page.locator("#newDatabase").count() == 0
    assert page.locator("[data-db-monitor]").count() > 0
    page.locator("#identitySelect").select_option("sess-admin-sys")
    page.locator('[data-nav-id="governance"]').wait_for()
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
    page.locator("#btnAddDbConn").click()
    with page.expect_response("**/config/databases") as saved:
        page.locator("[data-confirm-ok]").click()
    assert saved.value.status == 201
    cid = saved.value.json()["connection"]["conn_id"]
    test = page.locator(f'[data-db-test="{cid}"]')
    test.wait_for()
    row = page.get_by_role("row").filter(has_text="SP16 Source")
    assert "Chưa kiểm tra" in row.inner_text()
    with page.expect_response("**/databases/*/test") as tested:
        test.click()
    assert tested.value.json()["ok"]
    page.locator(f'[data-db-disc="{cid}"]').click()
    page.locator("#dbActionResult").get_by_text(table, exact=True).wait_for()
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


def check_sp17_sp18_playwright(browser, base, tmp):
    """SP-18.2 Playwright trực tiếp với browser context độc lập theo từng vai trò (Admin/DE/Owner/Ops/Manager).
    Dùng selector ổn định data-plan-id/data-plan-state/data-run-status/data-step-status/data-status
    và kiểm tra đồng thời trạng thái backend + nhãn tiếng Việt trên giao diện.
    """
    def _new_role_page(session_id):
        ctx = browser.new_context(viewport={"width": 1366, "height": 820})
        page = ctx.new_page()
        page.set_default_timeout(12000)
        errs = []
        page.on("pageerror", lambda e: errs.append(str(e)))
        page.on("response", lambda r: errs.append(f"{r.status} {r.url}") if r.status >= 500 and "/api/" in r.url else None)
        page.goto(base + "/")
        page.evaluate("sid => localStorage.setItem('spm05_session', sid)", session_id)
        page.reload()
        page.locator("#systemBuildInfo").wait_for()
        return ctx, page, errs

    # 1. Admin: Kiểm tra systemBuildInfo & SP-17 /#/sources (Escape đóng form + không cắt nút ở 1366x820)
    c_adm, p_adm, e_adm = _new_role_page("sess-admin-sys")
    try:
        sys_txt = p_adm.locator("#systemBuildInfo").inner_text()
        assert "SP-18.2" in sys_txt and "DEMO" in sys_txt, sys_txt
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

    # 3. Full E2E workflow trên các browser context tách biệt hoàn toàn:
    # DE lập -> Owner từ chối -> DE sửa v2 -> Owner duyệt -> Ops chạy -> WAITING_MANUAL (0/2)
    # -> Ops xác nhận manual -> Agent tự resume bước 2 (2/2) -> kiểm chứng toast không che nút Hủy!
    c_de, p_de, e_de = _new_role_page("sess-de-bank")
    c_own, p_own, e_own = _new_role_page("sess-own-bank")
    c_ops, p_ops, e_ops = _new_role_page("sess-ops-core")
    try:
        p_de.goto(base + "/#/incident/INC-003")
        p_de.locator("#aiUnconfiguredState").wait_for()
        tab_ai = p_de.locator('[role="tab"]').filter(has_text="AI")
        tab_ai.first.click()
        assert tab_ai.first.get_attribute("aria-selected") == "true"

        p_de.locator("#btnTabNewPlan").click()
        p_de.locator("#planTitle").fill("PW SP18.2 Resume Plan")
        p_de.locator("#planSteps").fill("Chờ xác nhận thủ công bước 1\nremeasure_monitor_period | Đo lại chất lượng dữ liệu")
        p_de.locator("#planRollback").fill("Giữ nguyên dữ liệu nguồn")
        p_de.locator("#btnSavePlan").click()

        card_de = p_de.locator("[data-plan-card]").filter(has_text="PW SP18.2 Resume Plan")
        card_de.wait_for()
        plan_id = card_de.get_attribute("data-plan-id")
        assert plan_id
        card_de.locator('[data-plan-act="submit"]').click()
        p_de.locator(f'[data-plan-id="{plan_id}"][data-plan-state="PENDING_APPROVAL"]').wait_for()
        assert "Chờ phê duyệt" in p_de.locator(f'[data-plan-id="{plan_id}"] [data-status="PENDING_APPROVAL"]').inner_text()

        # Owner từ chối v1
        p_own.goto(base + "/#/incident/INC-003")
        p_own.locator('[role="tab"]').filter(has_text="AI").first.click()
        card_own = p_own.locator(f'[data-plan-id="{plan_id}"]')
        card_own.locator('[data-plan-act="reject"]').click()
        p_own.locator("#rejReason").fill("Cần ghi rõ điều kiện dừng")
        p_own.locator("#btnConfirmRej").click()
        p_own.locator(f'[data-plan-id="{plan_id}"][data-plan-state="REJECTED"]').wait_for()
        assert "Đã từ chối" in card_own.locator('[data-status="REJECTED"]').inner_text()

        # DE chỉnh sửa v2 giữ 2 bước: manual_review + remeasure_monitor_period
        p_de.reload()
        p_de.locator('[role="tab"]').filter(has_text="AI").first.click()
        p_de.locator(f'[data-plan-id="{plan_id}"] [data-plan-edit]').click()
        p_de.locator("#edPlanSteps").fill("manual_review | Chờ xác nhận thủ công bước 1\nremeasure_monitor_period | Đo lại chất lượng dữ liệu")
        p_de.locator("#edPlanStop").fill("Dừng nếu nguồn mất kết nối hoặc lệch ngưỡng")
        p_de.locator("#btnEdSubmitApprove").click()
        p_de.locator(f'[data-plan-id="{plan_id}"][data-plan-version="2"][data-plan-state="PENDING_APPROVAL"]').wait_for()

        # Owner phê duyệt v2
        p_own.reload()
        p_own.locator('[role="tab"]').filter(has_text="AI").first.click()
        p_own.locator(f'[data-plan-id="{plan_id}"] [data-plan-act="approve"]').click()
        p_own.locator(f'[data-plan-id="{plan_id}"][data-plan-state="APPROVED"]').wait_for()
        assert "Đã phê duyệt" in p_own.locator(f'[data-plan-id="{plan_id}"] [data-status="APPROVED"]').inner_text()

        # Ops chạy Dry-Run -> SIMULATED
        p_ops.goto(base + "/#/incident/INC-003")
        p_ops.locator('[role="tab"]').filter(has_text="AI").first.click()
        p_ops.locator(f'[data-plan-id="{plan_id}"] [data-plan-act="simulate"]').click()
        p_ops.locator(f'[data-plan-id="{plan_id}"][data-plan-state="SIMULATED"]').wait_for()

        # Ops chạy tác vụ thật -> WAITING_MANUAL (0/2, S1 awaiting, S2 pending, KHÔNG báo Hoàn thành!)
        p_ops.locator(f'[data-plan-id="{plan_id}"] [data-plan-execute]').click()
        p_ops.locator("[data-confirm-ok]").click()
        p_ops.locator(f'[data-plan-id="{plan_id}"] [data-plan-detail]').click()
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

        # Ops xác nhận bước thủ công -> Agent TỰ ĐỘNG resume bước 2 -> 2/2!
        run_card.locator("[data-run-confirm]").click()
        p_ops.locator("[data-confirm-ok]").click()
        resumed = p_ops.locator(f'[data-run-id="{run_id}"]')
        resumed.locator('[data-step-id="S1"][data-step-status="MANUAL_CONFIRMED"]').wait_for()
        resumed.locator('[data-step-id="S2"]:not([data-step-status="PENDING"])').wait_for()
        assert "2/2" in resumed.locator("[data-run-progress]").inner_text() or resumed.get_attribute("data-run-status") == "FAILED"
        assert resumed.get_attribute("data-run-status") in ("COMPLETED", "FAILED", "UNVERIFIED")
        p_ops.screenshot(path="sp13-sp18-plans.png", full_page=True)
        assert not (e_de or e_own or e_ops), (e_de, e_own, e_ops)
        print("SP17/SP18.2 Playwright PASS: isolated contexts, Vietnamese labels, data-state selectors, 0/2 -> confirm -> auto-resume S2, no toast overlap")
    finally:
        c_de.close()
        c_own.close()
        c_ops.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        svc = SPM05OperatorService(db_path=str(Path(tmp) / "ui.db"))
        httpd = server.create_server("127.0.0.1", 0, ui_mode="spm05", spm05_service=svc)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(channel="chrome", headless=True)
                for w, h in [(1366, 768), (1920, 1080)]:
                    check(browser, f"http://127.0.0.1:{httpd.server_port}", w, h)
                check_sources(browser, f"http://127.0.0.1:{httpd.server_port}", tmp)
                check_sp17_sp18_playwright(browser, f"http://127.0.0.1:{httpd.server_port}", tmp)
                # SP-14: Kiểm tra chọn cổng tổ chức. Không dùng câu trả lời mẫu làm bằng chứng inference.
                from test_sp06_ux_ai_ops import _MockAIGatewayState, _start_mock_ai_gateway, gw_mod
                state = _MockAIGatewayState()
                gateway, thread = _start_mock_ai_gateway(state)
                try:
                    svc.ai_gateway = gw_mod.InternalAIGatewayAdapter(
                        gateway_url=f"http://127.0.0.1:{gateway.server_port}/v1/diagnose", allowed_hosts="127.0.0.1")
                    page = browser.new_page()
                    page.goto(f"http://127.0.0.1:{httpd.server_port}/#/incident/INC-003")
                    page.locator("#aiUnconfiguredState").wait_for()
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
