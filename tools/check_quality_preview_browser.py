#!/usr/bin/env python3
"""Optional local browser acceptance of the synthetic quality-page preview.

Requires Playwright and a local Chromium executable for development only. All
requests stay on a loopback server; no production website or data is touched.
"""
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
from test_quality_scorecard import fixture  # noqa: E402
from tools import quality_scorecard as quality  # noqa: E402


class LocalHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, preview, **kwargs):
        self.preview = Path(preview)
        super().__init__(*args, directory=str(ROOT / "site"), **kwargs)

    def translate_path(self, path):
        if path.startswith("/quality/"):
            return str(self.preview / Path(super().translate_path(path)).relative_to(ROOT / "site"))
        return super().translate_path(path)

    def log_message(self, *_args):
        pass


def main():
    from playwright.sync_api import Error, sync_playwright

    executable = os.environ.get("TABETAI_TEST_CHROMIUM") or shutil.which("chromium") or shutil.which("google-chrome")
    with TemporaryDirectory(prefix="quality-only-") as tmp:
        preview = Path(tmp, "preview")
        aggregate = Path(tmp, "synthetic.json")
        aggregate.write_text(json.dumps(fixture()))
        subprocess.run([sys.executable, str(ROOT / "tools/quality_scorecard.py"), "--output",
                        str(preview), "--aggregate", str(aggregate)], check=True)
        server = ThreadingHTTPServer(("127.0.0.1", 0), partial(LocalHandler, preview=preview))
        origin = f"http://127.0.0.1:{server.server_port}"
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        views = 0
        try:
            with sync_playwright() as playwright:
                try:
                    browser = playwright.chromium.launch(
                        executable_path=executable if os.environ.get("TABETAI_TEST_CHROMIUM") else None,
                        headless=True)
                except Error:
                    if not executable:
                        raise
                    browser = playwright.chromium.launch(executable_path=executable, headless=True)
                for lang in quality.LANGS:
                    for width in (320, 390, 1280):
                        for color in ("light", "dark"):
                            for js in (True, False):
                                context = browser.new_context(viewport={"width": width, "height": 844},
                                                              color_scheme=color, java_script_enabled=js)
                                context.route("**/*", lambda route: route.continue_()
                                              if route.request.url.startswith(origin + "/")
                                              else route.abort())
                                page = context.new_page()
                                url = origin + quality.route(lang)
                                assert page.goto(url).status == 200, url
                                assert page.locator("h1").is_visible(), url
                                assert page.locator("html").get_attribute("lang") == quality.ABOUT_META[lang][1]
                                assert page.locator(".quality-ratio").all_text_contents() == ["4 / 11", "0 / 5"]
                                assert page.locator(".quality-notice").first.is_visible()
                                detail = page.locator(".quality-section details").first
                                summary = detail.locator("summary")
                                summary.focus()
                                page.keyboard.press("Enter")
                                assert detail.get_attribute("open") is not None, (url, js)
                                assert page.evaluate("document.activeElement.tagName") == "SUMMARY"
                                outline = summary.evaluate("el => getComputedStyle(el).outlineStyle")
                                assert outline != "none", (url, outline)
                                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1"), (
                                    url, width, color, js)
                                if js:
                                    assert page.locator("html").get_attribute("data-theme") == color
                                if width == 390 and js:
                                    session = context.new_cdp_session(page)
                                    ax = session.send("Accessibility.getFullAXTree")["nodes"]
                                    assert any(n.get("role", {}).get("value") == "heading"
                                               and n.get("name", {}).get("value") == quality.labels(lang)["heading"]
                                               for n in ax), url
                                if width == 1280 and js:
                                    # CSS zoom exercises 200% layout, including long localized labels.
                                    # It is not a claim about macOS VoiceOver/browser settings.
                                    page.evaluate("document.documentElement.style.zoom = '2'")
                                    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1"), (
                                        url, "200% zoom", color)
                                views += 1
                                context.close()
                browser.close()
        finally:
            server.shutdown()
            server.server_close()
            thread.join()
    print(f"{views} local browser views passed, with keyboard/details, no-JS, light/dark, "
          "320/390/1280px and 200% CSS zoom checks.")


if __name__ == "__main__":
    main()
