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
    assert not errors, errors
    print(width, height, "PASS", len(choices), "provider options")
    page.close()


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
                browser.close()
        finally:
            httpd.shutdown()
            httpd.server_close()
            svc.close()
