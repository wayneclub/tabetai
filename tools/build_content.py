"""Generate README files, site/llms.txt, about pages and site/assets/i18n.js from single sources.

    python3 tools/build_content.py [--check]

Sources (edit these, never the generated files):
- content/facts.json        shared facts: countries, platforms, install commands, slogans
- content/readme/en.json    English README text, one key per block
- content/readme/template.md README structure shared by every language
- i18n/readme/<lang>.json   README translations, same keys as en.json
- i18n/site/llms.json       llms.txt summaries per language
- content/site/about-template.html + i18n/site/about-<lang>.json  about pages
- i18n/site/home-<lang>.json  homepage strings, emitted as site/assets/i18n.js
- i18n/site/cards-<lang>.json  demo card translations, emitted as the CARD_TR line of
                              site/assets/cards.js; the rest of that file is hand-kept

--check writes nothing and fails when a generated file differs or a
translation is missing a key. Tests call check() directly.
"""

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LANGS = ["en", "zh-TW", "zh-CN", "ja", "ko"]
README_FILES = {"en": "README.md", "zh-TW": "README.zh-TW.md", "zh-CN": "README.zh-CN.md",
                "ja": "README.ja.md", "ko": "README.ko.md"}


def load(path):
    return json.loads((ROOT / path).read_text(encoding="utf-8"))


def facts():
    return load("content/facts.json")


def readme_texts(lang):
    if lang == "en":
        return load("content/readme/en.json")
    return load(f"i18n/readme/{lang}.json")


def require_same_keys(name, reference, other):
    missing = sorted(set(reference) - set(other))
    extra = sorted(set(other) - set(reference))
    if missing or extra:
        raise ValueError(f"{name}: missing keys {missing}, extra keys {extra}")
    for key, value in reference.items():
        if isinstance(value, dict):
            require_same_keys(f"{name}.{key}", value, other[key])
        elif isinstance(value, list) and len(value) != len(other[key]):
            raise ValueError(f"{name}.{key}: {len(other[key])} items, English has {len(value)}")


def join_caps(lang, caps, labels):
    words = [labels[cap] for cap in caps]
    if lang == "en":
        if len(words) > 1:
            return ", ".join(words[:-1]) + " and " + words[-1]
        return words[0]
    return "、".join(words)


def platform_name(data, lang, name):
    return data.get("platform_local_names", {}).get(name, {}).get(lang, name)


MATRIX_HEADERS = {
    "en": ("Market", "Find", "Ratings", "Seats", "Booking", "Booking link", "Platforms"),
    "zh-TW": ("市場", "搜尋", "評分", "空位", "直接訂位", "跳轉訂位", "平台"),
    "zh-CN": ("市场", "搜索", "评分", "空位", "直接订位", "跳转订位", "平台"),
    "ja": ("市場", "検索", "評価", "空席", "直接予約", "予約リンク", "プラットフォーム"),
    "ko": ("시장", "검색", "평점", "빈자리", "직접 예약", "예약 링크", "플랫폼"),
}
OTHER_MARKET = {
    "en": ("Other regions worldwide", "Google Maps, Tripadvisor, OpenTable (where available)"),
    "zh-TW": ("全球其他地區", "Google Maps、Tripadvisor、OpenTable（視當地支援）"),
    "zh-CN": ("全球其他地区", "Google Maps、Tripadvisor、OpenTable（视当地支持）"),
    "ja": ("その他の地域（世界）", "Google Maps、Tripadvisor、OpenTable（対応地域）"),
    "ko": ("전 세계 기타 지역", "Google Maps, Tripadvisor, OpenTable(지원 지역)"),
}


def countries_markdown(lang, data, caps):
    headers = MATRIX_HEADERS[lang]
    lines = [
        "| " + " | ".join(headers) + " |",
        "| --- | :---: | :---: | :---: | :---: | :---: | --- |",
    ]
    for country in data["countries"]:
        all_caps = {cap for group in country["platforms"] for cap in group["caps"]}
        platforms = ", ".join(
            platform_name(data, lang, name)
            for group in country["platforms"]
            for name in group["names"]
        )
        mark = lambda cap: "✓" if cap in all_caps else "—"
        lines.append(
            f"| **{country['names'][lang]}** | {mark('find')} | {mark('ratings')} | "
            f"{mark('seats')} | {mark('booking')} | {mark('booking_link')} | {platforms} |"
        )
    other_label, other_platforms = OTHER_MARKET[lang]
    lines.append(f"| **{other_label}** | ✓ | ✓ | — | — | — | {other_platforms} |")
    return "\n".join(lines)


def lang_links(lang, data):
    parts = []
    for other in LANGS:
        name = data["language_names"][other]
        if other == lang:
            parts.append(f"<strong>{name}</strong>")
        else:
            parts.append(f'<a href="{README_FILES[other]}">{name}</a>')
    return '<p align="center">' + " · ".join(parts) + "</p>"


def render_readme(lang, data=None):
    data = data or facts()
    text = readme_texts(lang)
    require_same_keys(f"readme {lang}", readme_texts("en"), text)
    values = dict(text)
    if data.get("known_venue"):
        values["countries_note"] = text["countries_note"] + " " + data["known_venue"]["note"][lang]
    values.update(
        lang_links=lang_links(lang, data),
        slogan=data["slogan"][lang],
        install_command=data["install_command"][lang],
        features="\n".join(f"- {item}" for item in text["features"]),
        limits="\n".join(f"- {item}" for item in text["limits"]),
        countries=countries_markdown(lang, data, text["caps"]),
    )
    template = (ROOT / "content/readme/template.md").read_text(encoding="utf-8")
    out = template
    for key, value in values.items():
        if isinstance(value, str):
            out = out.replace("{{" + key + "}}", value)
    if "{{" in out:
        raise ValueError(f"README {lang}: unfilled placeholder in template")
    return out


def countries_sentence(data):
    """One English sentence listing every country and platform, for llms.txt."""
    caps = readme_texts("en")["caps"]
    parts = []
    for country in data["countries"]:
        groups = []
        for group in country["platforms"]:
            names = ", ".join(group["names"][:-1])
            if names:
                names += " and " + group["names"][-1]
            else:
                names = group["names"][0]
            groups.append(f"{names} for {join_caps('en', group['caps'], caps)}")
        name = country["names"]["en"]
        name = {"United States": "the US", "United Arab Emirates": "the United Arab Emirates"}.get(name, name)
        parts.append(f"{name} (" + "; ".join(groups) + ")")
    return ", ".join(parts[:-1]) + ", and " + parts[-1]


def render_llms(data=None):
    data = data or facts()
    texts = load("i18n/site/llms.json")
    blocks = ["# tabetai × Muse", ""]
    en = texts["en"]
    blocks += [f"> {en['summary']}", f"> {en['keywords_label']}: {en['keywords']}", ""]
    for lang in ["zh-TW", "zh-CN", "ja", "ko"]:
        item = texts[lang]
        sep = ": " if lang == "ko" else "："
        joiner = " " if lang == "ko" else ""
        blocks += [f"> {item['label']}{sep}{data['slogan'][lang]}{joiner}{item['summary']}",
                   f"> {item['keywords_label']}{sep}{item['keywords']}", ""]
    blocks += [
        "tabetai ranks restaurants by rating, review count, value, distance, and stated preferences, "
        "and books only after the user confirms. It supports Traditional Chinese, Simplified Chinese, "
        "English, Japanese, and Korean.",
        "",
        f"Supported countries and main platforms: {countries_sentence(data)}, plus optional "
        f"{data['optional_supplement']} food-note lookup. {data['known_venue']['note']['en']} "
        "Japan, Korea, Taiwan and the US are the most "
        "complete; Southeast Asia, Europe, the Middle East, Canada and Australia use their local platforms, with "
        "booking only where a local platform allows it and never guaranteed. "
        "Features include AI review summaries (pros, cons, and "
        "must-order dishes), seasonal, time-of-day and weather aware recommendations, open-now "
        "filtering, waitlist watching, cross-platform seat, points and cancellation comparison, trip "
        "meal planning, and favorites export.",
        "",
        "It is an unofficial open-source project, not affiliated or partnered with any of these "
        "platforms. All trademarks belong to their respective owners. Restaurants shown in the website "
        "demo are fictional.",
        "",
        "## Pages",
        "",
        "- [Interactive demo](https://tabetai.wayneclub.com/): try the chat flow with fictional restaurants",
        "- [關於 tabetai × Muse（繁體中文）](https://tabetai.wayneclub.com/about/): 功能、安裝方式、限制與常見問題",
        "- [关于 tabetai × Muse（简体中文）](https://tabetai.wayneclub.com/about/zh-cn/): 功能、安装方式、限制与常见问题",
        "- [About tabetai × Muse (English)](https://tabetai.wayneclub.com/about/en/): features, installation, limits, and FAQ",
        "- [tabetai × Muse について（日本語）](https://tabetai.wayneclub.com/about/ja/): 機能、インストール、制限、よくある質問",
        "- [tabetai × Muse 소개（한국어）](https://tabetai.wayneclub.com/about/ko/): 기능, 설치, 제한, 자주 묻는 질문",
        "",
        "## Source and documentation",
        "",
        "- [GitHub repository](https://github.com/wayneclub/tabetai): source code, MIT License",
        "- [README](https://raw.githubusercontent.com/wayneclub/tabetai/main/README.md): overview in English",
        "- [Installation guide](https://raw.githubusercontent.com/wayneclub/tabetai/main/INSTALL.md): how a Muse installs Tabetai",
        "- [Privacy and third parties](https://raw.githubusercontent.com/wayneclub/tabetai/main/docs/operations/privacy-and-third-parties.md): what is sent where",
        "",
    ]
    return "\n".join(blocks)


ABOUT_META = {  # lang: (folder, html lang, og locale)
    "zh-TW": ("", "zh-Hant", "zh_TW"),
    "zh-CN": ("zh-cn/", "zh-Hans", "zh_CN"),
    "en": ("en/", "en", "en_US"),
    "ja": ("ja/", "ja", "ja_JP"),
    "ko": ("ko/", "ko", "ko_KR"),
}
ABOUT_ORDER = ["zh-TW", "zh-CN", "en", "ja", "ko"]


def esc(text):
    return (text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;"))


def about_countries(lang, data, caps):
    name_sep = ", " if lang == "en" else "、"
    cap_sep = ", " if lang == "en" else "・"
    group_sep = "; " if lang == "en" else "；"
    rows = []
    for country in data["countries"]:
        groups = []
        for group in country["platforms"]:
            names = name_sep.join(platform_name(data, lang, name) for name in group["names"])
            words = cap_sep.join(caps[cap] for cap in group["caps"])
            groups.append(f"{names}（{words}）" if lang != "en" else f"{names} ({words})")
        rows.append(f'<section class="country"><h3>{esc(country["names"][lang])}</h3>'
                    f"<p>{group_sep.join(groups)}</p></section>")
    if data.get("known_venue"):
        venue = data["known_venue"]
        rows.append(f'<section class="country"><h3>{esc(venue["name"])}</h3>'
                    f"<p>{esc(venue['note'][lang])}</p></section>")
    return "\n".join(rows)


def render_about(lang, data):
    folder, html_lang, og_locale = ABOUT_META[lang]
    text = load(f"i18n/site/about-{lang}.json")
    require_same_keys(f"about {lang}", load("i18n/site/about-en.json"), text)
    template = (ROOT / "content/site/about-template.html").read_text(encoding="utf-8")
    template = template.split("\n", 1)[1]  # drop the source comment line
    menu = "".join(
        f'<a href="/about/{ABOUT_META[other][0]}" lang="{ABOUT_META[other][1]}" '
        f'hreflang="{ABOUT_META[other][1]}"'
        + (' aria-current="page"' if other == lang else "")
        + f'>{data["language_names"][other]}</a>'
        for other in ABOUT_ORDER)
    alternates = "\n".join(
        f'<meta property="og:locale:alternate" content="{ABOUT_META[other][2]}">'
        for other in ABOUT_ORDER if other != lang)
    values = {key: esc(value) for key, value in text.items() if isinstance(value, str)}
    values.update(
        folder=folder, html_lang=html_lang, og_locale=og_locale,
        og_alternates=alternates, lang_menu=menu,
        install_command=esc(data["install_command"][lang]),
        features="\n".join(f"<li><b>{esc(item['head'])}</b>{esc(item['body'])}</li>"
                           for item in text["features"]),
        countries=about_countries(lang, data, text["caps"]),
        faq="\n".join(f"<h3>{esc(item['q'])}</h3>\n<p>{esc(item['a'])}</p>"
                      for item in text["faq"]),
        footer_about=esc(text["footer"]["about"]), footer_faq=esc(text["footer"]["faq"]),
        footer_changelog=esc(text["footer"]["changelog"]),
        footer_privacy=esc(text["footer"]["privacy"]),
        footer_support=esc(text["footer"]["support"]),
    )
    out = template
    for key, value in values.items():
        out = out.replace("{{" + key + "}}", value)
    if "{{" in out:
        raise ValueError(f"about {lang}: unfilled placeholder in template")
    return out


def about_pages(data):
    return {f"site/about/{ABOUT_META[lang][0]}index.html": render_about(lang, data)
            for lang in ABOUT_ORDER}


def js_string(text):
    return json.dumps(text, ensure_ascii=False)


def js_template(template, args):
    """'Found {n} places' + ['n'] -> function(n){return 'Found '+n+' places'}"""
    pieces = re.split(r"\{(\w+)\}", template)  # text, name, text, name, ..., text
    if sorted(pieces[1::2]) != sorted(args):
        raise ValueError(f"template {template!r} must use each of {args} once")
    parts = [piece if n % 2 else js_string(piece) for n, piece in enumerate(pieces)]
    return "function(" + ",".join(args) + "){return " + "+".join(parts) + "}"


def js_object(data, functions):
    body = json.dumps(data, ensure_ascii=False)
    if not functions:
        return body
    inner = ",".join(f"{name}:{source}" for name, source in functions.items())
    return body[:-1] + "," + inner + "}"


def esc_text(text):
    """Escape for HTML text/attribute content, keeping a bare & (Q&A) as written."""
    return text.replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def install_sections(lang, data, box):
    folder = ABOUT_META[lang][0]
    command = esc_text(data["install_command"][lang])
    foot = box["footer"]
    return (
        '<div class="sec"><div class="installbox"><div class="installhead"><b>'
        + esc_text(box["title"]) + '</b></div><p class="installhint">'
        + esc_text(data["install_hint"][lang]) + '</p><div class="cmdbar"><code class="cmdtext">'
        + command + '</code><button class="copybtn" type="button" data-copy="' + command
        + '" data-label="' + esc_text(box["copy"]) + '" data-copied="' + esc_text(box["copied"])
        + '" aria-label="' + esc_text(box["copy"]) + '"><span class="copy-ic">'
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" '
        'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
        '<rect x="9" y="9" width="11" height="11" rx="2.5"/>'
        '<path d="M5 15H4.5A2.5 2.5 0 0 1 2 12.5v-8A2.5 2.5 0 0 1 4.5 2h8A2.5 2.5 0 0 1 15 4.5V5"/>'
        '</svg></span><span class="copy-check">'
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" '
        'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
        '<path d="M4.5 12.5 9.5 17.5 19.5 6.5"/></svg></span></button></div></div>'
        '<footer class="sitefoot"><span>© 2026 tabetai</span>'
        f'<a href="/about/{folder}">' + esc_text(foot["about"]) + "</a>"
        f'<a href="/about/{folder}#faq">' + esc_text(foot["faq"]) + "</a>"
        f'<a href="/changelog/{folder}">' + esc_text(foot["changelog"]) + "</a>"
        '<a href="#privacy" data-privacy>' + esc_text(foot["privacy"]) + "</a>"
        '<a href="https://github.com/wayneclub/tabetai" target="_blank" rel="noopener">GitHub</a>'
        '<a href="https://buymeacoffee.com/wayneclub" target="_blank" rel="noopener">'
        + esc_text(foot["support"]) + "</a></footer></div>")


def home_texts(lang):
    return load(f"i18n/site/home-{lang}.json")


DEMO_TEMPLATES = {"date": ["date", "day"], "minutes": ["n"], "walk": ["n"], "until": ["n"],
                  "stationWalk": ["station", "n"], "address": ["area", "block"]}
CARD_LANGS = ["en", "ja", "ko", "zh-CN"]  # the demo data itself is in zh-TW
CARD_TR_LINE = re.compile(r"^var CARD_TR=.*$", re.MULTILINE)


def render_cards_js():
    """site/assets/cards.js with its CARD_TR line rebuilt; the card HTML stays as it is.

    A null translation is left out: the page then falls back to locText()'s
    patterns, or shows the zh-TW text."""
    reference = load("i18n/site/cards-en.json")
    table = {}
    for lang in CARD_LANGS:
        text = load(f"i18n/site/cards-{lang}.json")
        require_same_keys(f"cards {lang}", reference, text)
        table[lang] = {source: value for source, value in text.items() if value is not None}
    line = "var CARD_TR=" + json.dumps(table, ensure_ascii=False, separators=(",", ":")) + ";"
    current = (ROOT / "site/assets/cards.js").read_text(encoding="utf-8")
    out, count = CARD_TR_LINE.subn(lambda _: line, current)
    if count != 1:
        raise ValueError(f"site/assets/cards.js: {count} CARD_TR lines, expected 1")
    return out


def render_i18n_js(data):
    reference = home_texts("en")
    per_lang = {}
    for lang in LANGS:
        text = home_texts(lang)
        require_same_keys(f"home {lang}", reference, text)
        per_lang[lang] = text

    def table(name, build):
        rows = ",".join(f"{js_string(lang)}:{build(lang, per_lang[lang])}" for lang in LANGS)
        return f"var {name}={{{rows}}};"

    def build_t(lang, text):
        body = dict(text["t"])
        box = body.pop("installBox")
        body["sections"] = install_sections(lang, data, box)
        functions = {
            "gotIt": js_template(body.pop("gotIt"), ["d"]),
            "peopleOpt": "function(n){return n>=5?" + js_string(body["peopleOpt"]["many"])
                         + ":" + js_template(body.pop("peopleOpt")["one"], ["n"])
                         .split("{return ", 1)[1].rsplit("}", 1)[0] + "}",
            "found": js_template(body.pop("found"), ["n"]),
            "availAt": js_template(body.pop("availAt"), ["t"]),
            "picked": js_template(body.pop("picked"), ["name", "why"]),
            "changed": js_template(body.pop("changed"), ["t"]),
        }
        return js_object(body, functions)

    def build_extra(lang, text):
        body = dict(text["extra"])
        vfmt = body.pop("vFmt")
        meal = "(lunch?" + js_string(vfmt["lunch"]) + ":" + js_string(vfmt["dinner"]) + ")"
        parts, rest = [], vfmt["template"]
        for arg in ["total", "meal", "per", "people"]:
            before, sep, rest = rest.partition("{" + arg + "}")
            if not sep:
                raise ValueError(f"vFmt template {vfmt['template']!r} has no {{{arg}}}")
            parts += [js_string(before), meal if arg == "meal" else arg]
        parts.append(js_string(rest))
        source = "function(total,per,people,lunch){return " + "+".join(parts) + "}"
        functions = {"vFmt": source, "vMsg": js_template(body.pop("vMsg"), ["total"])}
        return js_object(body, functions)

    def build_demo(lang, text):
        body = {key: value for key, value in text["demo"].items() if key not in ("stations", "areas")}
        functions = {name: js_template(body.pop(name), args) for name, args in DEMO_TEMPLATES.items()}
        return js_object(body, functions)

    def by_source(key):
        """{zh-TW name in the demo data: {language: translation}}"""
        return json.dumps({source: {lang: per_lang[lang]["demo"][key][source] for lang in CARD_LANGS}
                           for source in reference["demo"][key]}, ensure_ascii=False)

    lines = [
        "/* Generated by tools/build_content.py from i18n/site/home-<lang>.json and",
        "   content/facts.json. Edit those, not this file. */",
        table("T", build_t),
        table("EXTRA", build_extra),
        table("MODE_L10N", lambda lang, text: json.dumps(text["mode"], ensure_ascii=False)),
        "const META_KW=" + json.dumps({lang: per_lang[lang]["metaKw"] for lang in LANGS},
                                      ensure_ascii=False) + ";",
        "const META_DESC=" + json.dumps({lang: per_lang[lang]["metaDesc"] for lang in LANGS},
                                        ensure_ascii=False) + ";",
        table("PRIVACY", lambda lang, text: json.dumps(text["privacy"], ensure_ascii=False)),
        table("THEME_LABEL", lambda lang, text: json.dumps(text["theme"], ensure_ascii=False)),
        table("INSTALL_L10N", lambda lang, text: json.dumps(text["install"], ensure_ascii=False)),
        "var INSTALL_COMMAND=" + json.dumps(data["install_command"], ensure_ascii=False) + ";",
        "var LANGS=" + json.dumps([[lang, data["language_names"][lang]] for lang in ABOUT_ORDER],
                                  ensure_ascii=False) + ";",
        table("DEMO_L10N", build_demo),
        "var STATION_TR=" + by_source("stations") + ";",
        "var AREA_TR=" + by_source("areas") + ";",
    ]
    return "\n".join(lines) + "\n"


def generated():
    """{relative path: content} for every file this tool owns."""
    data = facts()
    out = {README_FILES[lang]: render_readme(lang, data) for lang in LANGS}
    out["site/llms.txt"] = render_llms(data)
    out.update(about_pages(data))
    js = render_i18n_js(data)
    if js:
        out["site/assets/i18n.js"] = js
    out["site/assets/cards.js"] = render_cards_js()
    return out


def check():
    """Relative paths whose committed content differs from the generated content."""
    stale = []
    for path, content in generated().items():
        target = ROOT / path
        if not target.exists() or target.read_text(encoding="utf-8") != content:
            stale.append(path)
    return stale


def main():
    if "--check" in sys.argv:
        stale = check()
        if stale:
            print("Out of date, run python3 tools/build_content.py: " + ", ".join(stale))
            return 1
        print("Generated content is up to date.")
        return 0
    for path, content in generated().items():
        target = ROOT / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        print("wrote", path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
