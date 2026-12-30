"""Write the website's "What's new" pages, site/changelog/, from CHANGELOG.md.

    python3 tools/changelog_pages.py [v1.0.0 v1.1.0 ...]

The arguments are the tags that have a GitHub Release; versions without one are left out. The header,
footer and styles come from the about page of the same language. The pages are created during the Pages
deploy, so they are not committed."""

from html import escape
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "src")]

from tabetai.application.update_check import parse_summaries, parse_version  # noqa: E402
from tools.release import section  # noqa: E402

URL = "https://tabetai.wayneclub.com"
RELEASES = "https://github.com/wayneclub/tabetai/releases"
FOLDERS = {"zh-TW": "", "zh-CN": "zh-cn/", "en": "en/", "ja": "ja/", "ko": "ko/"}
TEXT = {
    "zh-TW": {"title": "更新紀錄", "intro": "tabetai × Muse 每個版本新增和修正了什麼。",
              "empty": "還沒有發佈任何版本。", "more": "完整內容（英文）"},
    "zh-CN": {"title": "更新记录", "intro": "tabetai × Muse 每个版本新增和修正了什么。",
              "empty": "还没有发布任何版本。", "more": "完整内容（英文）"},
    "en": {"title": "What’s new", "intro": "What each version of tabetai × Muse adds and fixes.",
           "empty": "No version has been released yet.", "more": "Full notes"},
    "ja": {"title": "更新履歴", "intro": "tabetai × Muse の各バージョンで増えたこと、直ったこと。",
           "empty": "まだリリースされたバージョンはありません。", "more": "詳しい内容（英語）"},
    "ko": {"title": "업데이트 내역", "intro": "tabetai × Muse 버전별로 추가되고 고쳐진 내용이에요.",
           "empty": "아직 출시된 버전이 없어요.", "more": "전체 내용(영어)"},
}


def released(changelog, tags):
    """(version, date, summaries) of each released version, newest first."""
    rows = []
    for tag in sorted(tags, key=parse_version, reverse=True):
        version = tag.removeprefix("v")
        notes = section(changelog, version)
        day = re.search(rf"^## \[{re.escape(version)}\] - (\d{{4}}-\d\d-\d\d)$", changelog, re.M)
        summaries = parse_summaries(notes)
        if not day or set(FOLDERS) - set(summaries):
            raise ValueError(f"CHANGELOG.md has no date or not every summary for {version}")
        rows.append((version, day[1], summaries))
    return rows


def replace(pattern, new, html):
    """Replace every match. The about page must still have the part this page takes from it."""
    html, count = re.subn(pattern, lambda _: new, html, flags=re.S)
    if not count:
        raise ValueError(f"The about page no longer has {pattern}")
    return html


def page(about, lang, rows):
    folder, text = FOLDERS[lang], TEXT[lang]
    head, body = about.split("<body>")
    top = re.search(r'<div class="about-top">.*?</div>\n', body, re.S)
    if not top:
        raise ValueError("The about page no longer has its top bar")

    head = head.replace(f"{URL}/about/", f"{URL}/changelog/")
    title = f"{text['title']} | tabetai × Muse"
    head = replace(r"<title>.*?</title>", f"<title>{title}</title>", head)
    head = replace(r'<meta property="og:title"[^>]*>', f'<meta property="og:title" content="{title}">', head)
    for name in ('name="description"', 'property="og:description"'):
        head = replace(rf"<meta {name}[^>]*>", f'<meta {name} content="{text["intro"]}">', head)
    head = replace(r'<meta name="keywords"[^>]*>\n', "", head)

    entries = "\n".join(
        f'<h2 id="v{version}">{version}</h2>\n'
        f'<p><time datetime="{day}">{day}</time></p>\n'
        f"<p>{escape(summaries[lang])}</p>\n"
        f'<p><a href="{RELEASES}/tag/v{version}" target="_blank" rel="noopener">{text["more"]}</a></p>'
        for version, day, summaries in rows) or f"<p>{text['empty']}</p>"
    main = f"<main>\n{top[0]}<h1>{text['title']}</h1>\n<p>{text['intro']}</p>\n{entries}\n</main>"
    body = replace(r"<main>.*</main>", main, body)

    menu = re.search(r'<nav class="lang-menu".*?</nav>', body, re.S)
    if not menu:
        raise ValueError("The about page no longer has its language menu")
    body = body.replace(menu[0], menu[0].replace('href="/about/', 'href="/changelog/'))
    body = replace(r'(?<=class="nav-pill" href="/about/)[^"]*" aria-current="page"', f'{folder}"', body)
    body = replace(r'href="#faq"', f'href="/about/{folder}#faq"', body)
    here = f'<a href="/changelog/{folder}"'
    body = replace(re.escape(here + ">"), here + ' aria-current="page">', body)
    return f"{head}<body>{body}"


def build(site, changelog, tags):
    rows = released(changelog, tags)
    for lang, folder in FOLDERS.items():
        about = (site / "about" / folder / "index.html").read_text(encoding="utf-8")
        target = site / "changelog" / folder / "index.html"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(page(about, lang, rows), encoding="utf-8")


if __name__ == "__main__":
    build(ROOT / "site", (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"), sys.argv[1:])
