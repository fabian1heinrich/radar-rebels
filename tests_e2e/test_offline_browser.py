"""Offline proof in a real browser: every screen, every region, no foreign request.

Drives the running app with headless Chromium (Playwright sync API). Every request the page
makes is recorded; anything addressed to a host other than the app's own server is aborted
and fails the test. Page errors and console errors fail the test too.

For Germany the test also downloads the manifest and the HTML run report, replays the
manifest on the "Replay & verify" screen (expecting MATCH) and opens the report from
``file://`` to prove it is self-contained.

Environment:
    RR_BASE_URL        app under test (default http://127.0.0.1:8501)
    RR_SCREENSHOT_DIR  screenshots and per-region JSON reports (default /tmp/shots)
"""

import json
import os
import re
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import (
    Browser,
    BrowserContext,
    ConsoleMessage,
    Error,
    Locator,
    Page,
    Playwright,
    Request,
    Route,
    WebSocket,
    WebSocketRoute,
    expect,
    sync_playwright,
)

BASE_URL = os.environ.get("RR_BASE_URL", "http://127.0.0.1:8501").rstrip("/")
SHOT_DIR = Path(os.environ.get("RR_SCREENSHOT_DIR", "/tmp/shots"))
TIMEOUT_MS = 60_000
VIEWPORT = {"width": 1440, "height": 1000}
MAX_SHOT_HEIGHT = 8_000

# region_id -> pattern for its visible label in the "Exercise area" segmented control.
REGIONS = {
    "germany": r"^\s*Germany\s*$",
    "kaliningrad": r"Kaliningrad",
    "romania": r"^\s*Romania\s*$",
    "baltics": r"Baltic.Russian",
}
# Regions that also run Prepare & export (all of them; Germany is the required minimum).
FULL_FLOW = set(REGIONS)
# Regions that also download the manifest and report, replay and open the report.
REPLAY_FLOW = {"germany"}

# Console errors that are known to be harmless. Keep this list explicit and tiny.
BENIGN_CONSOLE_ERRORS = (
    # Chromium reports iframe `allow` features it does not know (Streamlit's component frames).
    re.compile(r"Unrecognized feature: '"),
    # Software WebGL (SwiftShader) performance notices from the deck.gl map, not failures.
    re.compile(r"GL Driver Message .*Performance"),
)
# Schemes that never leave the browser (file: is the downloaded report opened locally).
LOCAL_SCHEMES = {"data", "blob", "about", "chrome", "chrome-error", "file"}
# Vega-Lite chart container; the test id has changed across Streamlit releases.
VEGA = ", ".join(
    f'[data-testid="{testid}"]'
    for testid in ("stVegaLiteChart", "stArrowVegaLiteChart")
)
MAP_CANVAS = '[data-testid="stDeckGlJsonChart"] canvas'

_ORIGIN = urlsplit(BASE_URL)
_ALLOWED_NETLOC = _ORIGIN.netloc.lower()


def is_foreign(url: str) -> bool:
    """True for any URL that is not served by the app's own host and port."""
    parts = urlsplit(url)
    if parts.scheme.lower() in LOCAL_SCHEMES:
        return False
    netloc = parts.netloc.lower()
    default_port = {"http": 80, "ws": 80, "https": 443, "wss": 443}.get(
        parts.scheme, None
    )
    if parts.port is None and default_port is not None:
        netloc = f"{netloc}:{default_port}"
    allowed = _ALLOWED_NETLOC
    if _ORIGIN.port is None:
        allowed = f"{allowed}:{80 if _ORIGIN.scheme == 'http' else 443}"
    return netloc != allowed


@dataclass
class Recorder:
    """Everything the browser did that matters for the offline claim."""

    region: str
    step: str = "start"
    requests: list[str] = field(default_factory=list)
    foreign: list[str] = field(default_factory=list)
    websockets: list[str] = field(default_factory=list)
    console_errors: list[str] = field(default_factory=list)
    page_errors: list[str] = field(default_factory=list)
    steps_done: list[str] = field(default_factory=list)

    def on_request(self, request: Request) -> None:
        url = request.url
        self.requests.append(url)
        if is_foreign(url):
            self.foreign.append(f"[{self.step}] {request.method} {url}")

    def on_websocket(self, ws: WebSocket) -> None:
        self.websockets.append(ws.url)
        if is_foreign(ws.url):
            self.foreign.append(f"[{self.step}] WEBSOCKET {ws.url}")

    def on_foreign_websocket(self, ws: WebSocketRoute) -> None:
        # Never connect to the real server; just refuse.
        if not any(ws.url in entry for entry in self.foreign):
            self.foreign.append(f"[{self.step}] WEBSOCKET (blocked) {ws.url}")
        ws.close(code=1008, reason="blocked by offline test")

    def on_console(self, message: ConsoleMessage) -> None:
        if message.type != "error":
            return
        text = message.text
        if any(pattern.search(text) for pattern in BENIGN_CONSOLE_ERRORS):
            return
        location = message.location or {}
        where = location.get("url", "")
        self.console_errors.append(f"[{self.step}] {text} ({where})".strip())

    def on_page_error(self, error: Error) -> None:
        self.page_errors.append(f"[{self.step}] {error.name}: {error.message}")

    def problems(self) -> str:
        sections = []
        for title, items in (
            ("Foreign requests", self.foreign),
            ("Page errors", self.page_errors),
            ("Console errors", self.console_errors),
        ):
            if items:
                sections.append(
                    f"{title} ({len(items)}):\n" + "\n".join(f"  {i}" for i in items)
                )
        return "\n".join(sections)

    def assert_clean(self) -> None:
        problems = self.problems()
        if problems:
            print(problems)
        assert not problems, f"region {self.region}, step '{self.step}':\n{problems}"

    def report(self, outcome: str) -> dict:
        local_hosts = sorted(
            {urlsplit(u).netloc for u in self.requests if not is_foreign(u)}
        )
        return {
            "region": self.region,
            "base_url": BASE_URL,
            "outcome": outcome,
            "last_step": self.step,
            "steps_done": self.steps_done,
            "request_count": len(self.requests),
            "websocket_count": len(self.websockets),
            "hosts_contacted": local_hosts,
            "foreign_requests": self.foreign,
            "page_errors": self.page_errors,
            "console_errors": self.console_errors,
        }


# --------------------------------------------------------------------------- fixtures


@pytest.fixture(scope="session")
def playwright() -> Iterator[Playwright]:
    with sync_playwright() as p:
        yield p


@pytest.fixture(scope="session")
def browser(playwright: Playwright) -> Iterator[Browser]:
    browser = playwright.chromium.launch(
        headless=True,
        args=[
            "--disable-dev-shm-usage",
            # deck.gl needs WebGL; CI has no GPU, so use the software renderer.
            "--use-angle=swiftshader",
            "--enable-unsafe-swiftshader",
            # No background traffic from the browser itself (safe browsing, updates...).
            "--disable-background-networking",
            "--disable-component-update",
            "--disable-domain-reliability",
            "--no-first-run",
        ],
    )
    yield browser
    browser.close()


@pytest.fixture(scope="session", autouse=True)
def shot_dir() -> Path:
    SHOT_DIR.mkdir(parents=True, exist_ok=True)
    return SHOT_DIR


@contextmanager
def recorded_context(browser: Browser, region: str) -> Iterator[tuple[Page, Recorder]]:
    recorder = Recorder(region=region)
    context: BrowserContext = browser.new_context(
        viewport=VIEWPORT,
        service_workers="block",
        # Downloads come from the app's own /media endpoint; the replay step needs them.
        accept_downloads=True,
    )
    context.set_default_timeout(TIMEOUT_MS)
    context.set_default_navigation_timeout(TIMEOUT_MS)
    context.on("request", recorder.on_request)
    # Abort anything for another host; local traffic is not intercepted at all.
    context.route(is_foreign, _abort)
    context.route_web_socket(is_foreign, recorder.on_foreign_websocket)
    page = context.new_page()
    page.on("websocket", recorder.on_websocket)
    page.on("console", recorder.on_console)
    page.on("pageerror", recorder.on_page_error)
    outcome = "failed"
    try:
        yield page, recorder
        recorder.step = "end of test"
        recorder.assert_clean()
        outcome = "passed"
    except BaseException:
        _screenshot(page, f"FAILED-{region}-{_slug(recorder.step)}.png")
        raise
    finally:
        report = recorder.report(outcome)
        (SHOT_DIR / f"report-{region}.json").write_text(json.dumps(report, indent=2))
        print(
            f"\n[{region}] {outcome}: {report['request_count']} requests to "
            f"{report['hosts_contacted']}, {len(recorder.foreign)} foreign, "
            f"{len(recorder.page_errors)} page errors, "
            f"{len(recorder.console_errors)} console errors"
        )
        context.close()


def _abort(route: Route) -> None:
    route.abort("blockedbyclient")


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "step"


# --------------------------------------------------------------------------- helpers

IDLE_JS = """() => {
  const app = document.querySelector('[data-testid="stApp"]');
  if (!app) return false;
  const run = app.getAttribute('data-test-script-state');
  if (run !== null && run !== 'notRunning' && run !== 'compilationError') return false;
  const conn = app.getAttribute('data-test-connection-state');
  if (conn !== null && conn !== 'CONNECTED') return false;
  const status = document.querySelector('[data-testid="stStatusWidget"]');
  if (status && status.getClientRects().length > 0
      && /Running|Connecting|Stop/i.test(status.innerText)) return false;
  if (document.querySelector('[data-stale="true"]')) return false;
  if (document.querySelector('[data-testid="stAppSkeleton"]')) return false;
  const main = document.querySelector(
    '[data-testid="stMainBlockContainer"], [data-testid="block-container"]');
  return !!main && main.querySelector('[data-testid="stElementContainer"], .element-container') !== null;
}
"""


def wait_idle(page: Page, settle_ms: int = 400) -> None:
    """Wait until Streamlit has finished the current script run and rendered the page.

    A click starts a rerun asynchronously, so idle is only accepted once it holds on two
    checks ``settle_ms`` apart.
    """
    deadline = time.monotonic() + TIMEOUT_MS / 1000
    while True:
        remaining = max(1, int((deadline - time.monotonic()) * 1000))
        page.wait_for_function(IDLE_JS, timeout=remaining, polling=100)
        page.wait_for_timeout(settle_ms)
        if page.evaluate(IDLE_JS):
            return
        if time.monotonic() > deadline:
            raise TimeoutError("Streamlit did not become idle within the timeout")


def open_app(page: Page) -> None:
    page.goto(BASE_URL + "/", wait_until="domcontentloaded")
    expect(page.locator('[data-testid="stApp"]')).to_be_attached()
    wait_idle(page)
    expect(page.get_by_role("heading", name="EOB scope", level=1)).to_be_visible()


def keyed(page: Page, key: str) -> Locator:
    """The element container Streamlit tags with ``st-key-<key>``."""
    return page.locator(f".st-key-{key}")


def click_button(page: Page, key: str, label: str) -> None:
    """Click a keyed button, falling back to its visible label."""
    button = keyed(page, key).locator("button")
    if button.count() == 0:
        button = page.get_by_role("button", name=re.compile(re.escape(label)))
    button = button.first
    expect(button).to_be_enabled()
    expect(button).to_contain_text(label)
    button.click()
    wait_idle(page)


def map_title(page: Page) -> str:
    title = keyed(page, "card_map").locator(".panel-heading h2").first
    expect(title).to_be_visible()
    return title.inner_text().strip()


def choose_region(page: Page, region: str) -> str:
    """Pick the region by its visible label in the "Exercise area" segmented control."""
    control = keyed(page, "scope_region")
    if control.count() == 0:
        control = page.locator('[data-testid="stButtonGroup"]').filter(
            has=page.get_by_text("Exercise area")
        )
    expect(control.first).to_be_visible()
    option = control.first.locator("button").filter(
        has_text=re.compile(REGIONS[region])
    )
    expect(option).to_have_count(1)
    label = option.inner_text().strip()
    # The map card is titled with the active region. Clicking the active option again
    # would deselect it, so only click when another region is shown.
    if map_title(page) != label:
        option.click()
        wait_idle(page)
    expect(keyed(page, "card_map").locator(".panel-heading h2").first).to_have_text(
        label
    )
    return label


def expect_sized(locator: Locator, what: str) -> None:
    expect(locator).to_be_visible()
    box = locator.bounding_box()
    assert box and box["width"] > 0 and box["height"] > 0, f"{what} has no size: {box}"


def full_screenshot(page: Page, name: str) -> None:
    """Full-page shot; Streamlit scrolls an inner container, so grow the viewport first."""
    height = page.evaluate(
        """() => Math.max(
            document.documentElement.scrollHeight,
            ...[...document.querySelectorAll(
                '[data-testid="stMain"], [data-testid="stAppViewContainer"], section.main')]
              .map(e => e.scrollHeight))"""
    )
    tall = min(max(int(height), VIEWPORT["height"]), MAX_SHOT_HEIGHT)
    page.set_viewport_size({"width": VIEWPORT["width"], "height": tall})
    try:
        page.wait_for_timeout(800)
        page.screenshot(path=SHOT_DIR / name, full_page=True)
    finally:
        page.set_viewport_size(VIEWPORT)
    print(f"  screenshot {SHOT_DIR / name}")


def download(page: Page, key: str, label: str, target: Path) -> Path:
    """Click a keyed download button and save the file it delivers to ``target``."""
    button = keyed(page, key).locator("button, a, [role=button]")
    if button.count() == 0:
        button = page.locator('[data-testid="stDownloadButton"]').filter(has_text=label)
    button = button.first
    expect(button).to_be_visible()
    expect(button).to_contain_text(label)
    with page.expect_download(timeout=TIMEOUT_MS) as info:
        button.click()
    info.value.save_as(target)
    assert target.stat().st_size > 0, f"{label} delivered an empty file"
    print(f"  downloaded {target}")
    return target


def upload(page: Page, key: str, path: Path) -> None:
    """Hand ``path`` to a keyed st.file_uploader."""
    field = keyed(page, key).locator('input[type="file"]')
    if field.count() == 0:
        field = page.locator('[data-testid="stFileUploaderDropzoneInput"]')
    field.first.set_input_files(str(path))
    wait_idle(page)


def _screenshot(page: Page, name: str) -> None:
    try:
        page.screenshot(path=SHOT_DIR / name, full_page=True, timeout=10_000)
        print(f"  failure screenshot {SHOT_DIR / name}")
    except Error as error:  # the page may already be gone
        print(f"  could not take failure screenshot: {error}")


@contextmanager
def step(recorder: Recorder, page: Page, name: str) -> Iterator[None]:
    """One named step: fails with the step name, app exceptions and recorded problems."""
    recorder.step = name
    print(f"  [{recorder.region}] {name}")
    try:
        yield
        exceptions = page.locator('[data-testid="stException"]')
        if exceptions.count():
            text = "\n".join(exceptions.all_inner_texts())
            raise AssertionError(f"the app shows a Python exception:\n{text}")
    except BaseException as error:
        problems = recorder.problems()
        error.add_note(f"FAILED STEP: region {recorder.region}, step '{name}'")
        if problems:
            error.add_note(problems)
            print(problems)
        raise
    recorder.assert_clean()
    recorder.steps_done.append(name)


# --------------------------------------------------------------------------- the test


@pytest.mark.parametrize("region", list(REGIONS))
def test_every_screen_stays_offline(browser: Browser, region: str) -> None:
    with recorded_context(browser, region) as (page, rec):
        with step(rec, page, "open app"):
            open_app(page)

        with step(rec, page, "scope: choose region"):
            label = choose_region(page, region)
            expect(keyed(page, "card_map")).to_contain_text(label)

        with step(rec, page, "scope: map canvas"):
            expect_sized(page.locator(MAP_CANVAS).first, "map canvas")
            page.wait_for_timeout(1_000)  # let deck.gl draw before the screenshot
            full_screenshot(page, f"01-scope-{region}.png")

        with step(rec, page, "query: open"):
            click_button(page, "open_query", "Query emitter database")
            expect(
                page.get_by_role("heading", name="Emitter query", level=1)
            ).to_be_visible()

        with step(rec, page, "query: dataframe and charts"):
            frame = keyed(page, "card_query").locator('[data-testid="stDataFrame"]')
            expect_sized(frame.first, "query dataframe")
            chart = keyed(page, "card_overlap").locator(VEGA)
            if chart.count() == 0:
                chart = page.locator(VEGA)
            expect_sized(chart.first.locator(".marks").first, "spectrum chart")
            full_screenshot(page, f"02-query-{region}.png")

        if region not in FULL_FLOW:
            return

        with step(rec, page, "prepare: open"):
            click_button(page, "prepare_result", "Prepare these records")
            expect(
                page.get_by_role("heading", name="Prepare & export", level=1)
            ).to_be_visible()

        with step(rec, page, "prepare: run jobs"):
            click_button(page, "run_jobs", "Run selected jobs")
            review = page.locator(
                '.st-key-spectra_review, .st-key-card_review [data-testid="stDataFrame"]'
            ).first
            expect(review).to_be_visible()
            wait_idle(page)

        with step(rec, page, "prepare: apply decisions"):
            click_button(page, "apply_decisions", "Apply decisions")
            expect(page.get_by_text("Median RF span (MHz)").first).to_be_visible()
            metrics = page.locator('[data-testid="stMetric"]')
            assert metrics.count() >= 4, (
                f"expected result metrics, got {metrics.count()}"
            )
            expect_sized(
                keyed(page, "card_compare").locator(VEGA).first, "result chart"
            )
            full_screenshot(page, f"03-prepare-{region}.png")

        with step(rec, page, "prepare: downloads"):
            for key, text in (
                ("download_rows", "Download prepared CSV"),
                ("download_manifest", "Download manifest (JSON)"),
            ):
                button = keyed(page, key).locator("button, a, [role=button]")
                if button.count() == 0:
                    button = page.locator('[data-testid="stDownloadButton"]').filter(
                        has_text=text
                    )
                expect(button.first).to_be_visible()
                expect(button.first).to_contain_text(text)

        if region in REPLAY_FLOW:
            replay_and_report(page, rec, region)

        with step(rec, page, "final: no foreign requests"):
            assert rec.requests, "no requests were recorded at all"
            assert rec.websockets, "the Streamlit WebSocket was never opened"
            assert not rec.foreign, "foreign requests:\n" + "\n".join(rec.foreign)


def replay_and_report(page: Page, rec: Recorder, region: str) -> None:
    """Download manifest and report, replay the manifest, open the report offline."""
    manifest_path = SHOT_DIR / f"manifest-{region}.json"
    report_path = SHOT_DIR / f"run-report-{region}.html"

    with step(rec, page, "prepare: download manifest and report"):
        download(page, "download_manifest", "Download manifest (JSON)", manifest_path)
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        assert manifest["schema"] == "radar-rebels/manifest/v2", manifest["schema"]
        assert manifest["scope"]["region_id"] == region
        download(page, "download_report", "Download run report (HTML)", report_path)

    with step(rec, page, "replay: open"):
        click_button(page, "nav_replay", "Replay & verify")
        expect(
            page.get_by_role("heading", name="Replay & verify", level=1)
        ).to_be_visible()

    with step(rec, page, "replay: upload manifest"):
        upload(page, "replay_upload", manifest_path)
        summary = keyed(page, "card_replay_summary")
        expect(summary).to_be_visible()
        expect(summary).to_contain_text(manifest["run_id"])

    with step(rec, page, "replay: run and verify"):
        click_button(page, "replay_run", "Replay run")
        verdict = page.locator(".rr-verdict-word").first
        expect(verdict).to_have_text("MATCH")
        expect(page.locator(".rr-verdict-match").first).to_be_visible()
        expect(keyed(page, "card_replay_result")).to_contain_text(
            manifest["outputs"]["prepared_csv"]["sha256"]
        )
        full_screenshot(page, f"04-replay-{region}.png")

    with step(rec, page, "report: open from file:// with no request leaving"):
        url = report_path.resolve().as_uri()
        assert not is_foreign(url), url
        made: list[str] = []
        report = page.context.new_page()
        report.on("request", lambda request: made.append(request.url))
        report.on("console", rec.on_console)
        report.on("pageerror", rec.on_page_error)
        try:
            report.goto(url, wait_until="load")
            report.wait_for_load_state("networkidle")
            expect(report.locator("body")).to_contain_text("SYNTHETIC / UNCLASSIFIED")
            expect(report.locator("body")).to_contain_text(manifest["run_id"])
            assert made, "opening the report recorded no request at all"
            outside = [
                u for u in made if urlsplit(u).scheme.lower() not in LOCAL_SCHEMES
            ]
            assert not outside, "the report made requests:\n" + "\n".join(outside)
            assert not rec.foreign, "foreign requests:\n" + "\n".join(rec.foreign)
            report.set_viewport_size(VIEWPORT)
            report.screenshot(path=SHOT_DIR / f"05-report-{region}.png", full_page=True)
            print(f"  screenshot {SHOT_DIR / f'05-report-{region}.png'}")
        finally:
            report.close()
