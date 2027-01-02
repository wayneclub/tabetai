"""Generate README files, site/llms.txt, static pages and site/assets/i18n.js from single sources.

    python3 tools/build_content.py [--check]

Sources (edit these, never the generated files):
- content/facts.json        shared facts: countries, platforms, install commands, slogans
- content/readme/en.json    English README text, one key per block
- content/readme/template.md README structure shared by every language
- i18n/readme/<lang>.json   README translations, same keys as en.json
- i18n/site/llms.json       llms.txt summaries per language
- content/site/document-template.html  shared document chrome
- content/site/about-template.html + i18n/site/about-<lang>.json  about pages
- i18n/site/home-<lang>.json (privacy)  privacy pages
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
LANGS = ["en", "zh-TW", "zh-CN", "ja", "ko", "es"]
README_FILES = {"en": "README.md", "zh-TW": "README.zh-TW.md", "zh-CN": "README.zh-CN.md",
                "ja": "README.ja.md", "ko": "README.ko.md", "es": "README.es.md"}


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
    if lang in ("en", "es"):
        if len(words) > 1:
            return ", ".join(words[:-1]) + (" and " if lang == "en" else " y ") + words[-1]
        return words[0]
    return "、".join(words)


def platform_name(data, lang, name):
    return data.get("platform_local_names", {}).get(name, {}).get(lang, name)


TABLE_HEADERS = {
    "en": ("Region", "Country", "Local platforms"),
    "zh-TW": ("地區", "國家", "當地平台"),
    "zh-CN": ("地区", "国家", "当地平台"),
    "ja": ("地域", "国", "現地のプラットフォーム"),
    "ko": ("지역", "국가", "현지 플랫폼"),
    "es": ("Región", "País", "Plataformas locales"),
}


def list_words(lang, words):
    return (", " if lang in ("en", "ko", "es") else "、").join(words)


def local_platforms(data, country):
    """The platforms worth naming for one country. A shared one is named only where it takes the booking."""
    shared = data["shared_platforms"]["names"]
    return tuple(name for group in country["platforms"] for name in group["names"]
                 if name not in shared or "booking" in group["caps"])


def region_rows(data):
    """[(region, [(countries, platforms)])]. Neighbours that use the same platforms share one row."""
    known = {country["id"]: country for country in data["countries"]}
    listed = [name for region in data["regions"] for name in region["countries"]]
    if sorted(listed) != sorted(known):
        raise ValueError(f"facts.json: regions and countries differ: {sorted(set(listed) ^ set(known))}")
    out = []
    for region in data["regions"]:
        rows = {}
        for name in region["countries"]:
            rows.setdefault(local_platforms(data, known[name]), []).append(known[name])
        out.append((region, [(countries, platforms) for platforms, countries in rows.items()]))
    return out


def countries_markdown(lang, data):
    lines = ["| " + " | ".join(TABLE_HEADERS[lang]) + " |", "| --- | --- | --- |"]
    for region, rows in region_rows(data):
        for at, (countries, platforms) in enumerate(rows):
            head = f"**{region['names'][lang]}**" if at == 0 else ""
            lines.append(f"| {head} | {list_words(lang, [one['names'][lang] for one in countries])} | "
                         f"{list_words(lang, [platform_name(data, lang, name) for name in platforms])} |")
    shared = data["shared_platforms"]
    lines.append(f"| **{shared['label'][lang]}** | | {list_words(lang, shared['names'])} |")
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
        values["countries_note"] = data["known_venue"]["note"][lang] + ("" if lang in ("zh-TW", "zh-CN", "ja") else " ") + text["countries_note"]
    values.update(
        lang_links=lang_links(lang, data),
        slogan=data["slogan"][lang],
        install_command=data["install_command"][lang],
        features="\n".join(f"- {item}" for item in text["features"]),
        limits="\n".join(f"- {item}" for item in text["limits"]),
        countries=countries_markdown(lang, data),
        countries_intro=load(f"i18n/site/about-{lang}.json")["countries_intro"],
    )
    template = (ROOT / "content/readme/template.md").read_text(encoding="utf-8")
    out = template
    for key, value in values.items():
        if isinstance(value, str):
            out = out.replace("{{" + key + "}}", value)
    if "{{" in out:
        raise ValueError(f"README {lang}: unfilled placeholder in template")
    return out


def countries_list(data):
    """English lines with every country, platform and what it does, for llms.txt."""
    caps = readme_texts("en")["caps"]
    lines = []
    known = {country["id"]: country for country in data["countries"]}
    for region in data["regions"]:
        rows = {}
        for name in region["countries"]:
            text = "; ".join(f"{', '.join(group['names'])} ({join_caps('en', group['caps'], caps)})"
                             for group in known[name]["platforms"])
            rows.setdefault(text, []).append(known[name]["names"]["en"])
        lines += [f"- {', '.join(names)}: {text}" for text, names in rows.items()]
    shared = data["shared_platforms"]
    return [*lines, f"- {shared['label']['en']}: {', '.join(shared['names'])} (where they cover the place)"]


def render_llms(data=None):
    data = data or facts()
    texts = load("i18n/site/llms.json")
    blocks = ["# tabetai × Muse", ""]
    en = texts["en"]
    blocks += [f"> {en['summary']}", f"> {en['keywords_label']}: {en['keywords']}", ""]
    for lang in ["zh-TW", "zh-CN", "ja", "ko", "es"]:
        item = texts[lang]
        sep = ": " if lang in ("ko", "es") else "："
        joiner = " " if lang in ("ko", "es") else ""
        blocks += [f"> {item['label']}{sep}{data['slogan'][lang]}{joiner}{item['summary']}",
                   f"> {item['keywords_label']}{sep}{item['keywords']}", ""]
    blocks += [
        "tabetai ranks restaurants by rating, review count, value, distance, and stated preferences, "
        "and books only after the user confirms. It supports Traditional Chinese, Simplified Chinese, "
        "English, Japanese, Korean, and Spanish.",
        "",
        "Japan, Korea, Taiwan and the US are the most complete, and booking support is widest in Japan. "
        "Tabi finds and compares restaurants, checks free tables where a platform shows them, and books on "
        "supported platforms after the user confirms. The user does any login, payment or verification. "
        "Some platforms, such as Resy, only give a booking link. A booking is never guaranteed. "
        "Features include AI review summaries (pros, cons, and "
        "must-order dishes), seasonal, time-of-day and weather aware recommendations, open-now "
        "filtering, waitlist watching, cross-platform seat, points and cancellation comparison, trip "
        "meal planning, and favorites export.",
        "",
        "It is an unofficial open-source project, not affiliated or partnered with any of these "
        "platforms. All trademarks belong to their respective owners. Restaurants shown in the website "
        "demo are fictional.",
        "",
        "## Countries and platforms",
        "",
        *countries_list(data),
        "",
        f"{data['known_venue']['note']['en']} Optional food notes come from {data['optional_supplement']}.",
        "",
        "## Pages",
        "",
        "- [Interactive demo](https://tabetai.wayneclub.com/): try the chat flow with fictional restaurants",
        "- [關於 tabetai × Muse（繁體中文）](https://tabetai.wayneclub.com/about/): 功能、安裝方式、限制與常見問題",
        "- [关于 tabetai × Muse（简体中文）](https://tabetai.wayneclub.com/about/zh-cn/): 功能、安装方式、限制与常见问题",
        "- [About tabetai × Muse (English)](https://tabetai.wayneclub.com/about/en/): features, installation, limits, and FAQ",
        "- [tabetai × Muse について（日本語）](https://tabetai.wayneclub.com/about/ja/): 機能、インストール、制限、よくある質問",
        "- [tabetai × Muse 소개（한국어）](https://tabetai.wayneclub.com/about/ko/): 기능, 설치, 제한, 자주 묻는 질문",
        "- [Acerca de tabetai × Muse (español)](https://tabetai.wayneclub.com/about/es/): funciones, instalación, límites y preguntas frecuentes",
        "",
        "## Source and documentation",
        "",
        "- [Privacy Policy](https://tabetai.wayneclub.com/privacy/en/): website and skill privacy, in six languages",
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
    "es": ("es/", "es", "es_ES"),
}
ABOUT_ORDER = ["zh-TW", "zh-CN", "en", "ja", "ko", "es"]


def privacy_folder(lang):
    """All fixed policy URLs name their locale, even Traditional Chinese."""
    return lang.lower() + "/"


def privacy_path(lang):
    return "/privacy/" + privacy_folder(lang)


def esc(text):
    return (text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;"))


def about_countries(lang, data):
    def words(names):
        """Each name in a span of its own, so that a line never breaks inside one."""
        *most, last = [f"<span>{esc(name)}" for name in names]
        return "".join(f"{name}{list_words(lang, ('', '')).rstrip()}</span>{' ' if lang in ('en', 'ko', 'es') else '<wbr>'}" for name in most) + f"{last}</span>"

    def row(countries, platforms):
        return f"<div><dt>{words(countries)}</dt><dd>{words(platforms)}</dd></div>"

    out = []
    for region, rows in region_rows(data):
        body = "".join(row([one["names"][lang] for one in countries],
                           [platform_name(data, lang, name) for name in platforms]) for countries, platforms in rows)
        out.append(f'<section class="region"><h3>{esc(region["names"][lang])}</h3><dl>{body}</dl></section>')
    shared = data["shared_platforms"]
    out.append(f'<section class="region"><h3>{esc(shared["label"][lang])}</h3><p>{words(shared["names"])}</p></section>')
    return "\n".join(out)


def faq_data(text, html_lang):
    """The questions of the page as schema.org data, for search engines and AI search."""
    page = {"@context": "https://schema.org", "@type": "FAQPage", "inLanguage": html_lang,
            "mainEntity": [{"@type": "Question", "name": item["q"], "acceptedAnswer": {"@type": "Answer", "text": item["a"]}}
                           for item in text["faq"]]}
    return json.dumps(page, ensure_ascii=False).replace("</", "<\\/")


def fill_template(template, values):
    for key, value in values.items():
        template = template.replace("{{" + key + "}}", value)
    if "{{" in template:
        raise ValueError("Unfilled placeholder in site template")
    return template


def site_template(name):
    # The first line describes the source, never public page content.
    return (ROOT / "content/site" / name).read_text(encoding="utf-8").split("\n", 1)[1]


def document(lang, data, *, route, title, description, og_description,
             content, keywords=None, schema=None, analytics=False, gateway=False):
    """Shared document chrome and locale URLs; the page body has a single source."""
    folder, html_lang, og_locale = ABOUT_META[lang]
    labels = load(f"i18n/site/about-{lang}.json")
    require_same_keys(f"about {lang}", load("i18n/site/about-en.json"), labels)

    def path(language):
        return privacy_path(language) if route == "privacy" else f"/{route}/{ABOUT_META[language][0]}"

    def url(language):
        return "https://tabetai.wayneclub.com" + path(language)

    menu = "".join(
        f'<a href="{path(other)}" lang="{ABOUT_META[other][1]}" '
        f'hreflang="{ABOUT_META[other][1]}"'
        + (' aria-current="page"' if other == lang else "")
        + f'>{esc(data["language_names"][other])}</a>'
        for other in ABOUT_ORDER)
    alternates = "\n".join(
        f'<link rel="alternate" hreflang="{ABOUT_META[other][1]}" href="{url(other)}">'
        for other in ABOUT_ORDER)
    alternates += f'\n<link rel="alternate" hreflang="x-default" href="{url("en")}">'
    og_alternates = "\n".join(
        f'<meta property="og:locale:alternate" content="{ABOUT_META[other][2]}">'
        for other in ABOUT_ORDER if other != lang)
    values = {key: esc(value) for key, value in labels.items() if isinstance(value, str)}
    values.update(
        folder=folder, html_lang=html_lang, og_locale=og_locale,
        page_url=url(lang), page_alternates=alternates,
        og_alternates=og_alternates, lang_menu=menu,
        title=esc(title), description=esc(description), og_description=esc(og_description),
        keywords_meta=f'<meta name="keywords" content="{esc(keywords)}">' if keywords else "",
        page_schema=f'<script type="application/ld+json">{schema}</script>' if schema else "",
        analytics=(ROOT / "content/site/analytics.html").read_text(encoding="utf-8").rstrip() if analytics else "",
        about_current=' aria-current="page"' if route == "about" else "",
        privacy_current=' aria-current="page"' if route == "privacy" else "",
        privacy_href=privacy_path(lang),
        locale_router='<script src="/assets/locale.js" data-privacy-gateway></script>\n' if gateway else "",
        faq_href="#faq" if route == "about" else f"/about/{folder}#faq",
        page_content=content.rstrip(),
        **{f"footer_{key}": esc(value) for key, value in labels["footer"].items()},
    )
    values["language_picker"] = (
        fill_template(site_template("language-picker.html").strip(), values) if route != "privacy" else "")
    return fill_template(site_template("document-template.html"), values)


def render_about(lang, data):
    text = load(f"i18n/site/about-{lang}.json")
    require_same_keys(f"about {lang}", load("i18n/site/about-en.json"), text)
    html_lang = ABOUT_META[lang][1]
    values = {key: esc(value) for key, value in text.items() if isinstance(value, str)}
    values.update(
        install_command=esc(data["install_command"][lang]),
        features="\n".join(f"<li><b>{esc(item['head'])}</b>{esc(item['body'])}</li>"
                           for item in text["features"]),
        countries=about_countries(lang, data),
        countries_note=esc(data["known_venue"]["note"][lang]),
        faq="\n".join(f"<h3>{esc(item['q'])}</h3>\n<p>{esc(item['a'])}</p>"
                      for item in text["faq"]),
    )
    return document(lang, data, route="about", title=text["title"],
                    description=text["description"], og_description=text["og_description"],
                    content=fill_template(site_template("about-template.html"), values),
                    keywords=text["keywords"], schema=faq_data(text, html_lang), analytics=True)


def render_privacy(lang, data, *, gateway=False):
    # Use the existing translations verbatim, including the actual policy
    # revision date and formatted paragraph/list HTML. No new tracking.
    text = home_texts(lang)["privacy"]
    require_same_keys(f"privacy {lang}", home_texts("en")["privacy"], text)
    sections = text["sections"]
    content = (f'<article class="privacy-document">\n<h1>{esc(text["title"])}</h1>\n'
               f'<p class="privacy-updated">{esc(text["updated"])}</p>\n'
               + "\n".join(f"<h2>{esc(heading)}</h2>\n{body}" for heading, body in sections)
               + "\n</article>")
    title = f'{text["title"]} | tabetai × Muse'
    # The existing first paragraph describes the policy's scope. No claims
    # from the About page, product FAQ schema or analytics loader are copied.
    description = re.sub(r"<[^>]+>", "", sections[0][1].split("</p>", 1)[0])
    return document(lang, data, route="privacy", title=title, description=description,
                    og_description=description, content=content, gateway=gateway)


def about_pages(data):
    return {f"site/about/{ABOUT_META[lang][0]}index.html": render_about(lang, data)
            for lang in ABOUT_ORDER}


def privacy_pages(data):
    fixed = {f"site{privacy_path(lang)}index.html": render_privacy(lang, data) for lang in ABOUT_ORDER}
    # The language-neutral entry contains the same Traditional policy as a
    # no-JavaScript fallback. Only its small router negotiates browser language.
    fixed["site/privacy/index.html"] = render_privacy("zh-TW", data, gateway=True)
    return fixed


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
        f'<a href="{privacy_path(lang)}" data-privacy>' + esc_text(foot["privacy"]) + "</a>"
        '<a href="https://github.com/wayneclub/tabetai" target="_blank" rel="noopener">GitHub</a>'
        '<a href="https://buymeacoffee.com/wayneclub" target="_blank" rel="noopener">'
        + esc_text(foot["support"]) + "</a></footer></div>")


def home_texts(lang):
    return load(f"i18n/site/home-{lang}.json")


DEMO_TEMPLATES = {"date": ["date", "day"], "minutes": ["n"], "walk": ["n"], "until": ["n"],
                  "stationWalk": ["station", "n"], "address": ["area", "block"]}
CARD_LANGS = ["en", "ja", "ko", "zh-CN", "es"]  # the demo data itself is in zh-TW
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
        body["privacyHref"] = privacy_path(lang)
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
        "const META_TITLE=" + json.dumps({lang: per_lang[lang]["metaTitle"] for lang in LANGS},
                                       ensure_ascii=False) + ";",
        "const META_DESC=" + json.dumps({lang: per_lang[lang]["metaDesc"] for lang in LANGS},
                                        ensure_ascii=False) + ";",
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
    out.update(privacy_pages(data))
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
