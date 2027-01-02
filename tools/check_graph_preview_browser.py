#!/usr/bin/env python3
"""Optional local Chromium verification of the graph preview; never visits production."""
from functools import partial
from http.server import ThreadingHTTPServer
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from threading import Thread

from check_quality_preview_browser import LocalHandler, ROOT
from tools import graph_preview as graph


class Handler(LocalHandler):
    def translate_path(self, path):
        resolved = super().translate_path(path)
        if path.startswith("/graph/"):
            return str(self.preview / Path(resolved).relative_to(ROOT/"site"))
        return resolved


def main():
    from playwright.sync_api import sync_playwright
    exe = os.environ.get("TABETAI_TEST_CHROMIUM") or shutil.which("chromium")
    with TemporaryDirectory(prefix="graph-acceptance-") as temp, sync_playwright() as pw:
        preview = Path(temp)/"preview"
        graph.write_preview(preview)
        server = ThreadingHTTPServer(("127.0.0.1",0),partial(Handler,preview=preview))
        thread = Thread(target=server.serve_forever,daemon=True)
        thread.start()
        origin = f"http://127.0.0.1:{server.server_port}"
        browser = None
        try:
            browser = pw.chromium.launch(executable_path=exe,headless=True,args=["--disable-background-networking"])
            count = 0
            for lang in graph.LANGS:
                title = graph.labels(lang)["title"]
                for width in (320,390,1280):
                    for theme in ("light","dark"):
                        for js in (False,True):
                            external, errors = [], []
                            context = browser.new_context(viewport=dict(width=width,height=850),color_scheme=theme,
                                                          java_script_enabled=js,reduced_motion="reduce")
                            def local_only(route):
                                if route.request.url.startswith(origin+"/"):
                                    return route.continue_()
                                external.append(route.request.url)
                                return route.abort()
                            context.route("**/*",local_only)
                            p = context.new_page()
                            p.on("pageerror",lambda e:errors.append(str(e)))
                            assert p.goto(origin+"/graph/"+graph.ABOUT_META[lang][0]).status == 200
                            assert p.get_by_role("heading",name=title,exact=True).is_visible()
                            assert p.locator("meta[name='robots']").get_attribute("content")=="noindex,nofollow"
                            assert not p.locator("link[rel='canonical']").count()
                            assert p.locator("#graph-list > li").count()==2
                            assert "3 / 2" in p.locator("#graph-visible").inner_text()
                            assert p.get_by_text(graph.labels(lang)["capped_no"],exact=True).is_visible()
                            if js:
                                selector = p.get_by_role("combobox",name=graph.labels(lang)["focus"])
                                selector.focus(); p.keyboard.press("ArrowDown")
                                p.wait_for_function("document.querySelector('#graph-list').children.length === 1")
                                assert "2 / 1" in p.locator("#graph-visible").inner_text()
                                p.keyboard.press("Tab")
                                assert p.evaluate("document.activeElement.id") == "graph-reset"
                                p.keyboard.press("Enter")
                                assert p.locator("#graph-list > li").count()==2
                                assert p.locator("#graph-map [data-node]").count()==3
                                assert p.locator("#graph-map line[marker-end]").count()==2
                                assert p.evaluate("matchMedia('(prefers-reduced-motion: reduce)').matches")
                            else:
                                assert not p.locator("#graph-controls").is_visible()
                                d=p.locator(".graph-atlas details").last
                                d.locator("summary").focus();p.keyboard.press("Enter")
                                assert d.get_attribute("open") is not None
                            if width==390:
                                ax=context.new_cdp_session(p).send("Accessibility.getFullAXTree")["nodes"]
                                assert any(n.get("role",{}).get("value")=="heading" and
                                           n.get("name",{}).get("value")==title for n in ax)
                                assert any(n.get("role",{}).get("value")=="list" for n in ax)
                            if width==1280:
                                p.evaluate("document.documentElement.style.zoom='2'")
                            assert p.evaluate("document.documentElement.scrollWidth <= innerWidth + 1"),(width,lang,theme,js)
                            assert not external and not errors,(external,errors)
                            count += 1
                            context.close()
            print(f"{count} local Chromium views: six locales; 320/390/1280px, both themes, JS on/off, keyboard, AX, reduced motion and 200% CSS zoom.")
        finally:
            if browser:
                browser.close()
            server.shutdown();server.server_close();thread.join()


if __name__=="__main__":
    main()
