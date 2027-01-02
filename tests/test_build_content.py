"""README, about pages, llms.txt and homepage strings come from single sources.

Edit content/facts.json, content/readme/, i18n/readme/ or i18n/site/, then run
python3 tools/build_content.py. These tests fail when a generated file was
hand-edited, a translation lost a key, or a shared fact drifted between
surfaces.
"""
import json
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools import build_content  # noqa: E402


class GeneratedContentTest(unittest.TestCase):
    def test_generated_files_are_up_to_date(self):
        self.assertEqual(build_content.check(), [],
                         "run python3 tools/build_content.py")

    def test_every_readme_has_every_section(self):
        for lang, name in build_content.README_FILES.items():
            text = (ROOT / name).read_text(encoding="utf-8")
            self.assertEqual(text.count("\n## "), 6, name)
            self.assertIn(build_content.facts()["install_command"][lang], text, name)
            for other in build_content.README_FILES.values():
                if other != name:
                    self.assertIn(f'href="{other}"', text, name)

    def test_missing_translation_key_fails(self):
        english = build_content.readme_texts("en")
        broken = dict(build_content.readme_texts("ja"))
        del broken["why"]
        with self.assertRaises(ValueError):
            build_content.require_same_keys("readme ja", english, broken)

    def test_facts_reach_every_surface(self):
        data = build_content.facts()
        llms = (ROOT / "site/llms.txt").read_text(encoding="utf-8")
        for country in data["countries"]:
            self.assertIn(country["names"]["en"].replace("United States", "the US"), llms)
            for group in country["platforms"]:
                for name in group["names"]:
                    self.assertIn(name, llms)
        for lang in build_content.LANGS:
            folder = build_content.ABOUT_META[lang][0]
            about = (ROOT / f"site/about/{folder}index.html").read_text(encoding="utf-8")
            self.assertIn(data["install_command"][lang], about, lang)
            for country in data["countries"]:
                self.assertIn(country["names"][lang], about, lang)
            readme = (ROOT / build_content.README_FILES[lang]).read_text(encoding="utf-8")
            for surface in (about, readme):
                self.assertIn("TheFork", surface, lang)
                self.assertIn(data["known_venue"]["name"], surface, lang)
                self.assertIn(data["known_venue"]["note"][lang], surface, lang)
        self.assertIn(data["known_venue"]["note"]["en"], llms)

    def test_the_short_list_merges_neighbours_and_names_shared_platforms_once(self):
        data = build_content.facts()
        rows = {region["names"]["en"]: rows for region, rows in build_content.region_rows(data)}
        self.assertEqual(len(rows["Europe"]), 1)
        self.assertEqual(sum(len(countries) for each in rows.values() for countries, _ in each), len(data["countries"]))
        japan, *_ = rows["East Asia"]
        self.assertIn("OpenTable", japan[1])  # it takes the booking there
        self.assertNotIn("Google Maps", {name for each in rows.values() for _, names in each for name in names})
        data["regions"][0]["countries"].remove("japan")
        with self.assertRaises(ValueError):
            build_content.region_rows(data)

    def test_about_pages_carry_their_questions_as_data(self):
        for lang in build_content.LANGS:
            page = (ROOT / f"site/about/{build_content.ABOUT_META[lang][0]}index.html").read_text(encoding="utf-8")
            found = json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>', page).group(1))
            asked = [item["q"] for item in build_content.load(f"i18n/site/about-{lang}.json")["faq"]]
            self.assertEqual([item["name"] for item in found["mainEntity"]], asked, lang)

    def test_privacy_pages_keep_the_existing_policy_verbatim(self):
        """The policy lives only in the home locale files, not a second translation table."""
        home_js = (ROOT / "site/assets/i18n.js").read_text(encoding="utf-8")
        self.assertNotIn("var PRIVACY=", home_js)
        for lang in build_content.LANGS:
            folder, html_lang, og_locale = build_content.ABOUT_META[lang]
            policy = build_content.home_texts(lang)["privacy"]
            privacy_url = build_content.privacy_path(lang)
            html = (ROOT / f"site{privacy_url}index.html").read_text(encoding="utf-8")
            self.assertIn(f'<html lang="{html_lang}">', html, lang)
            self.assertIn(f'<h1>{build_content.esc(policy["title"])}</h1>', html, lang)
            self.assertIn(f'<p class="privacy-updated">{build_content.esc(policy["updated"])}</p>', html, lang)
            article = html.split('<article class="privacy-document">', 1)[1].split("</article>", 1)[0]
            self.assertEqual(article.count("<h2>"), len(policy["sections"]), lang)
            for title, body in policy["sections"]:
                self.assertIn(f'<h2>{build_content.esc(title)}</h2>\n{body}', article, lang)
            self.assertNotIn("googletagmanager.com", html, lang)
            self.assertNotIn("FAQPage", html, lang)
            self.assertIn(f'<meta property="og:locale" content="{og_locale}">', html, lang)
            self.assertIn(f'href="{privacy_url}" aria-current="page"', html, lang)
            self.assertIn(f'href="/about/{folder}#faq"', html, lang)
            self.assertIn(f'href="/changelog/{folder}"', html, lang)
            for marker in ('class="privacy-languages"', 'class="lang-dd"', 'data-privacy-gateway'):
                self.assertNotIn(marker, html, lang)
            about = (ROOT / f"site/about/{folder}index.html").read_text(encoding="utf-8")
            self.assertIn(f'href="{privacy_url}"', about, lang)
            self.assertIn('class="lang-dd"', about, lang)
        llms = (ROOT / "site/llms.txt").read_text(encoding="utf-8")
        self.assertIn("https://tabetai.wayneclub.com/privacy/en/", llms)

    def test_privacy_sitemap_reciprocal_alternates(self):
        from xml.etree import ElementTree
        ns = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9", "x": "http://www.w3.org/1999/xhtml"}
        rows = ElementTree.parse(ROOT / "site/sitemap.xml").findall("sm:url", ns)
        privacy = {r.findtext("sm:loc", namespaces=ns): r for r in rows
                   if r.findtext("sm:loc", namespaces=ns).startswith("https://tabetai.wayneclub.com/privacy/")}
        expected = {meta[1]: "https://tabetai.wayneclub.com" + build_content.privacy_path(lang)
                    for lang, meta in build_content.ABOUT_META.items()}
        self.assertEqual(set(privacy), set(expected.values()))
        expected["x-default"] = expected["en"]
        for url, row in privacy.items():
            self.assertEqual({a.get("hreflang"): a.get("href") for a in row.findall("x:link", ns)}, expected, url)

    def test_privacy_gateway_contains_same_traditional_policy(self):
        entry = (ROOT / "site/privacy/index.html").read_text(encoding="utf-8")
        fixed = (ROOT / "site/privacy/zh-tw/index.html").read_text(encoding="utf-8")
        self.assertIn('<link rel="canonical" href="https://tabetai.wayneclub.com/privacy/zh-tw/">', entry)
        self.assertIn('<script src="/assets/locale.js" data-privacy-gateway></script>', entry)
        self.assertEqual(entry.replace('<script src="/assets/locale.js" data-privacy-gateway></script>\n', ""), fixed)
        self.assertNotIn('class="lang-dd"', entry)
        self.assertNotIn('class="privacy-languages"', entry)
        for fragment in ('id="privacy"', 'href="/privacy/"', '<script src="/assets/locale.js"></script>'):
            self.assertIn(fragment, (ROOT / "site/index.html").read_text(encoding="utf-8"))

    @unittest.skipUnless(shutil.which("node"), "requires Node to exercise browser-language JS")
    def test_shared_locale_detector_and_redirects(self):
        script = r"""
const fs = require("fs");
const vm = require("vm");
const assert = require("assert/strict");
const resolver = fs.readFileSync("site/assets/locale.js", "utf8");
const translations = fs.readFileSync("site/assets/i18n.js", "utf8");
const home = fs.readFileSync("site/index.html", "utf8");
const prefix = home.slice(home.indexOf("var lang = window.TabetaiLocale"), home.indexOf("function x()"));
for (const [languages, language, expected] of [
  [["zh-TW"], "", "zh-TW"], [["zh-Hant-HK"], "", "zh-TW"],
  [["zh-CN"], "", "zh-CN"], [["zh-Hans"], "", "zh-CN"],
  [["ja-JP"], "", "ja"], [["ko-KR"], "", "ko"],
  [["es-ES"], "", "es"], [["en-US"], "", "en"],
  [["fr-FR", "ja-JP"], "", "ja"], [["de-DE"], "", "en"],
  [[], "zh-TW", "zh-TW"]
]) {
  const destination = "/privacy/" + expected.toLowerCase() + "/";
  const seen = [];
  let hashchange;
  let context = {
    navigator: {languages, language},
    document: {currentScript: {hasAttribute: () => true}},
    location: {hash: "#privacy", replace: p => seen.push(p)},
    localStorage: {getItem() { throw Error("unexpected preference read"); },
                   setItem() { throw Error("unexpected preference write"); }},
    addEventListener: (name, fn) => { if (name === "hashchange") hashchange = fn; }
  };
  context.window = context;
  vm.createContext(context);
  vm.runInContext(resolver, context);
  assert.deepEqual(seen, [destination]); // only the generic entry requests navigation
  assert.equal(context.TabetaiLocale.detect(), expected);
  context.document.currentScript.hasAttribute = () => false;
  seen.length = 0;
  vm.runInContext(resolver, context);
  assert.deepEqual(seen, []); // homepage uses the same resolver but doesn't redirect
  vm.runInContext(translations, context);
  vm.runInContext(prefix, context);
  assert.deepEqual(seen, [destination]); // legacy homepage hash
  assert.ok(vm.runInContext("t().sections", context).includes('href="' + destination + '" data-privacy'));
  vm.runInContext("lang = 'zh-TW'", context); // simulated manual page choice
  seen.length = 0;
  hashchange();
  assert.deepEqual(seen, ["/privacy/zh-tw/"]);
  assert.equal(vm.runInContext("t().privacyHref", context), "/privacy/zh-tw/");
}
"""
        subprocess.run(["node", "-e", script], cwd=ROOT, check=True, capture_output=True, timeout=30)

    def test_homepage_keeps_no_demo_translations(self):
        home = (ROOT / "site/index.html").read_text(encoding="utf-8")
        script = home.split('<script src="assets/i18n.js"></script>', 1)[1]
        self.assertEqual(re.findall(r"""['"]?zh-CN['"]?\s*:|\b(?:en|ja|ko)\s*:\s*['"]""", script), [],
                         "put demo translations in i18n/site/home-<lang>.json")
        for name in ("LANGS", "DEMO_L10N", "STATION_TR", "AREA_TR"):
            self.assertNotRegex(script, rf"var {name}\s*=")
            self.assertIn(name, script)

    def test_demo_names_are_translated_in_every_language(self):
        source = build_content.home_texts("zh-TW")["demo"]
        for key in ("stations", "areas"):
            self.assertEqual(list(source[key]), list(source[key].values()), "zh-TW is the source text")
        for lang in build_content.LANGS:
            demo = build_content.home_texts(lang)["demo"]
            self.assertEqual(len(demo["weekdays"]), 7, lang)
            for key in ("stations", "areas"):
                self.assertTrue(all(demo[key].values()), lang)

    def test_a_demo_card_translation_edited_by_hand_is_caught(self):
        path = ROOT / "site/assets/cards.js"
        cards = path.read_text(encoding="utf-8")
        self.assertEqual(build_content.render_cards_js(), cards)
        line = build_content.CARD_TR_LINE.search(cards).group()
        table = json.loads(line[len("var CARD_TR="):-1])
        self.assertEqual(list(table), build_content.CARD_LANGS)
        for lang, words in table.items():
            source = build_content.load(f"i18n/site/cards-{lang}.json")
            self.assertEqual(words, {key: value for key, value in source.items() if value is not None}, lang)
            self.assertTrue(all(words.values()), lang)

    def test_template_placeholders_may_move_but_not_vanish(self):
        self.assertEqual(build_content.js_template("{b} of {a}", ["a", "b"]),
                         'function(a,b){return ""+b+" of "+a+""}')
        for broken in ("{a}", "{a} {b} {c}", "{a} {a}"):
            with self.assertRaises(ValueError):
                build_content.js_template(broken, ["a", "b"])

    def test_install_box_hint_stays_one_line_without_stats(self):
        home = (ROOT / "site/assets/i18n.js").read_text(encoding="utf-8")
        for lang in build_content.LANGS:
            self.assertIn(build_content.facts()["install_hint"][lang], home, lang)
            self.assertIn(build_content.facts()["install_command"][lang], home, lang)

    def test_the_homepage_describes_itself_like_its_translations(self):
        page = (ROOT / "site/index.html").read_text(encoding="utf-8")
        chinese, english = (build_content.load(f"i18n/site/home-{lang}.json")["metaDesc"] for lang in ("zh-TW", "en"))
        fixed = re.findall(r'<meta (?:name|property)="(?:og:|twitter:)?description" content="([^"]*)"', page)
        self.assertEqual(fixed, [chinese] * 3)
        self.assertEqual(re.findall(r'"description": "([^"]*)"', page), [english])
        self.assertIn(f'<div id="introExtra"><p>{chinese}</p><p lang="en">{english}</p>', page)

        guide = (ROOT / "docs/development/discoverability.md").read_text(encoding="utf-8")
        self.assertIn(f"“{english}”", guide)  # what the GitHub description should say

    def test_public_lists_name_every_market_and_platform_with_seats(self):
        """Turkey, the Emirates and half of the platforms that show free tables were once missing."""
        sys.path.insert(0, str(ROOT / "src"))
        from tabetai.providers import markets
        codes = {"japan": "JP", "korea": "KR", "taiwan": "TW", "united_states": "US", "hong_kong": "HK", "singapore": "SG",
                 "thailand": "TH", "malaysia": "MY", "vietnam": "VN", "indonesia": "ID", "philippines": "PH", "canada": "CA",
                 "australia": "AU", "france": "FR", "spain": "ES", "italy": "IT", "united_kingdom": "GB", "germany": "DE",
                 "netherlands": "NL", "belgium": "BE", "switzerland": "CH", "portugal": "PT", "austria": "AT", "sweden": "SE",
                 "poland": "PL", "united_arab_emirates": "AE", "turkey": "TR"}
        plain = lambda name: re.sub("[ _]|place$", "", name.casefold())  # noqa: E731
        listed = {codes[country["id"]]: country["platforms"] for country in build_content.facts()["countries"]}
        self.assertEqual(set(markets._ROUTES) - set(listed), {"CN"})  # not advertised: only map listings
        for market, groups in listed.items():
            shown = {plain(name) for group in groups if "seats" in group["caps"] for name in group["names"]}
            routed = {plain(name) for name in markets._ROUTES.get(market, {}).get("seats", markets.Route()).direct}
            self.assertLessEqual(routed, shown, market)
        for lang in build_content.LANGS:
            intro = build_content.load(f"i18n/site/about-{lang}.json")["countries_intro"]
            self.assertIn(str(len(listed)), intro, lang)

    def test_every_language_discloses_the_same_third_parties(self):
        """One language's line once sat in another language's page."""
        counts = {lang: [body.count("<li>") for _, body in build_content.load(f"i18n/site/home-{lang}.json")["privacy"]["sections"]]
                  for lang in build_content.LANGS}
        for lang, found in counts.items():
            self.assertEqual(found, counts["en"], lang)

    def test_the_privacy_policy_names_every_platform(self):
        data = build_content.facts()
        names = {name for country in data["countries"] for group in country["platforms"] for name in group["names"]}
        names |= {data["known_venue"]["name"], data["optional_supplement"], "Cloudflare", "GitHub"}
        for lang in build_content.LANGS:
            third_parties = build_content.load(f"i18n/site/home-{lang}.json")["privacy"]["sections"][6][1]
            for name in names - {"Google Maps", "Naver Place"}:  # worded in each language, and Naver covers more than Place
                self.assertIn(build_content.platform_name(data, lang, name), third_parties, lang)
            self.assertIn("Naver", third_parties, lang)
            self.assertRegex(third_parties, "Google (Maps|地圖|地图|マップ|지도)", lang)

    def test_korean_text_has_no_full_width_punctuation(self):
        texts = {path.name: path.read_text(encoding="utf-8")
                 for path in (ROOT / "i18n/readme/ko.json", *(ROOT / "i18n/site").glob("*-ko.json"))}
        strings = json.loads((ROOT / "src/tabetai/localization/locale/strings.json").read_text(encoding="utf-8"))
        texts["strings.json"] = json.dumps(strings["I18N"]["ko"], ensure_ascii=False)
        for name, text in texts.items():
            self.assertEqual(re.findall("[가-힣][。，！？；]", text), [], name)


if __name__ == "__main__":
    unittest.main()
