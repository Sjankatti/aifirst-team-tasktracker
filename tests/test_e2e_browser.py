"""End-to-end browser tests: a real server and a real Chrome, clicking through the new features.

Skipped unless Playwright is installed and a Chrome/Chromium binary is available
(`pip install playwright` and either `playwright install chromium` or set CHROME_PATH).
"""
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
import pytest

pytestmark = pytest.mark.e2e
playwright_sync = pytest.importorskip("playwright.sync_api")
ROOT = Path(__file__).resolve().parent.parent
CHROME = os.getenv("CHROME_PATH") or shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")

SEED = """
import sys; sys.path.insert(0, {root!r})
from app.db import Base, SessionLocal, engine
from tests.demo_seed import seed
Base.metadata.create_all(engine)
with SessionLocal() as db: seed(db)
"""


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def server():
    tmp = tempfile.mkdtemp()
    env = {**os.environ, "DATABASE_URL": f"sqlite:///{tmp}/e2e.db", "SECRET_KEY": "e2e-secret", "SCHEDULER_ENABLED": "false",
           "LLM_PROVIDER": "none", "PYTHONPATH": str(ROOT)}
    subprocess.run([sys.executable, "-c", SEED.format(root=str(ROOT))], env=env, check=True, cwd=ROOT)
    port = _free_port()
    proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(port), "--log-level", "warning"],
                            env=env, cwd=ROOT)
    base = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            if httpx.get(base + "/api/health", timeout=1).status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.1)
    else:
        proc.kill()
        pytest.fail("server did not start")
    yield base
    proc.terminate()
    proc.wait(10)


@pytest.fixture(scope="module")
def browser():
    with playwright_sync.sync_playwright() as p:
        kwargs = {"executable_path": CHROME} if CHROME else {}
        try:
            b = p.chromium.launch(headless=True, args=["--no-sandbox"], **kwargs)
        except Exception as e:  # pragma: no cover - environment without a browser
            pytest.skip(f"No browser available: {e}")
        yield b
        b.close()


@pytest.fixture
def page(browser, server):
    ctx = browser.new_context(base_url=server, accept_downloads=True, viewport={"width": 1280, "height": 900})
    pg = ctx.new_page()
    errors: list[str] = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    # The logo file is optional (the app shows a text badge without it), so its 404 is expected.
    pg.on("console", lambda m: m.type == "error" and not m.text.startswith("Failed to load resource") and errors.append(m.text))
    pg.on("response", lambda r: r.status >= 400 and "dsu-logo" not in r.url and errors.append(f"{r.status} {r.url}"))
    pg.errors = errors
    yield pg
    ctx.close()


def login(page, email, password):
    page.goto("/#/login")
    page.fill("#email", email)
    page.fill("#password", password)
    page.click("button[type=submit]")
    page.wait_for_selector("#topbar:not([hidden])")


def open_task(page, title):
    page.goto("/#/tasks")
    page.click(f"text={title}")
    page.wait_for_selector("#timeCard h2")


def test_time_log_repeat_and_duplicate(page):
    login(page, "manager@example.com", "Manager123!")
    open_task(page, "Security review of file upload endpoint")
    # Time log
    page.fill("#tHours", "1.5")
    page.fill("#tNote", "Code walkthrough")
    page.click("#timeAdd")
    page.wait_for_selector("#timeCard td:has-text('Code walkthrough')")
    assert "1.5 h" in page.inner_text("#timeCard")
    # Repeat
    page.click("#repeatEdit")
    page.select_option("#rFreq", "weekly")
    page.click("#dlgSubmit")
    page.wait_for_selector("#repeatCard .flag-repeat")
    assert "Every week" in page.inner_text("#repeatCard")
    # Duplicate
    page.click("#dupBtn")
    page.fill("#dTitle", "Security review, round two")
    page.click("#dlgSubmit")
    page.wait_for_selector("h1:has-text('Security review, round two')")
    assert page.errors == []


def test_mention_hint_inserts_name(page):
    login(page, "priya@example.com", "Employee123!")
    open_task(page, "Security review of file upload endpoint")
    page.wait_for_selector("#mentionHint [data-mention]")
    page.click("#mentionHint [data-mention]")
    assert page.input_value("#cbody").startswith("@Asha Rao")
    page.fill("#cbody", page.input_value("#cbody") + "please check")
    page.click("#commentBtn")
    page.wait_for_selector(".comment:has-text('please check')")
    assert page.errors == []


def test_bulk_priority_and_calendar_export(page):
    login(page, "manager@example.com", "Manager123!")
    page.goto("/#/tasks?status=not_started")
    page.wait_for_selector("#selAll")
    boxes = page.locator("[data-sel]")
    n = boxes.count()
    assert n >= 2
    boxes.nth(0).check()
    boxes.nth(1).check()
    assert page.is_visible("#bulkBar") and "2 selected" in page.inner_text("#bulkCount")
    page.click("[data-bulk=priority]")
    page.select_option("#bPrio", "urgent")
    page.click("#dlgSubmit")
    page.wait_for_selector(".toast:has-text('Updated 2 tasks')")
    with page.expect_download() as dl:
        page.click("#icsLink")
    path = dl.value.path()
    assert Path(path).read_text().startswith("BEGIN:VCALENDAR")
    assert page.errors == []


def test_employee_sees_no_bulk_controls(page):
    login(page, "priya@example.com", "Employee123!")
    page.goto("/#/tasks")
    page.wait_for_selector("#taskResults table")
    assert page.locator("#selAll").count() == 0 and page.locator("#icsLink").count() == 1
    assert page.errors == []


def test_detailed_person_analysis_page(page):
    login(page, "manager@example.com", "Manager123!")
    page.goto("/#/analysis")
    page.wait_for_selector("#h-person")
    page.click("#h-person ~ .table-wrap a:has-text('Priya Sharma')")
    page.wait_for_selector("h1:has-text('Priya Sharma')")
    for h in ("#h-good", "#h-focus", "#h-trend", "#h-est", "#h-rev", "#h-blk", "#h-tc", "#h-cats", "#h-open", "#h-done"):
        assert page.is_visible(h), h
    assert page.locator(".wk-chart svg rect").count() > 0
    page.click("#paAi")
    page.wait_for_selector("#paAiCard .narrative")
    assert "Overview" in page.inner_text("#paAiCard")
    page.click("[data-days='30']")
    page.wait_for_function("location.hash.includes('start=')")
    page.select_option("#pa-person", label="Rahul Verma")
    page.wait_for_selector("h1:has-text('Rahul Verma')")
    with page.expect_download() as dl:
        page.click("#paCsv")
    assert Path(dl.value.path()).read_text().startswith("Rahul Verma")
    assert page.errors == []


def test_employee_opens_own_detailed_analysis(page):
    login(page, "priya@example.com", "Employee123!")
    page.goto("/#/analysis")
    page.click("text=My detailed analysis")
    page.wait_for_selector("h1:has-text('Priya Sharma')")
    assert page.locator("#pa-person").count() == 0
    assert page.errors == []
