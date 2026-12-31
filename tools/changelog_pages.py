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
              "empty": "還沒有發佈任何版本。", "more": "完整內容（英文）",
              "groups": {"Added": "新增", "Changed": "改善", "Fixed": "修正", "Removed": "移除", "Security": "安全"}},
    "zh-CN": {"title": "更新记录", "intro": "tabetai × Muse 每个版本新增和修正了什么。",
              "empty": "还没有发布任何版本。", "more": "完整内容（英文）",
              "groups": {"Added": "新增", "Changed": "改进", "Fixed": "修复", "Removed": "移除", "Security": "安全"}},
    "en": {"title": "What’s new", "intro": "What each version of tabetai × Muse adds and fixes.",
           "empty": "No version has been released yet.", "more": "Full notes",
           "groups": {"Added": "Added", "Changed": "Changed", "Fixed": "Fixed", "Removed": "Removed", "Security": "Security"}},
    "ja": {"title": "更新履歴", "intro": "tabetai × Muse の各バージョンで増えたこと、直ったこと。",
           "empty": "まだリリースされたバージョンはありません。", "more": "詳しい内容（英語）",
           "groups": {"Added": "追加", "Changed": "改善", "Fixed": "修正", "Removed": "削除", "Security": "セキュリティ"}},
    "ko": {"title": "업데이트 내역", "intro": "tabetai × Muse 버전별로 추가되고 고쳐진 내용이에요.",
           "empty": "아직 출시된 버전이 없어요.", "more": "전체 내용(영어)",
           "groups": {"Added": "추가", "Changed": "개선", "Fixed": "수정", "Removed": "제거", "Security": "보안"}},
}
STYLE = """<style>
.cl-entry{border:1px solid var(--line);border-radius:20px;padding:22px 24px;margin:22px 0;background:var(--card);box-shadow:var(--shadow)}
.cl-head{display:flex;align-items:baseline;gap:14px;flex-wrap:wrap}
.cl-head h2{margin:0}
.cl-head time{color:var(--sub);font-size:14px}
.cl-entry>p{font-size:17px;line-height:1.65;margin:12px 0 0}
.cl-chips{display:flex;gap:8px;flex-wrap:wrap;margin-top:16px}
.cl-chips span{font-size:13px;color:var(--accent);background:var(--accent-bg);border:1px solid var(--accent-bd);border-radius:999px;padding:3px 12px}
.cl-details{margin-top:16px;border-top:1px solid var(--line-soft);padding-top:14px}
.cl-details summary{cursor:pointer;color:var(--accent);font-weight:600}
.cl-details h3{margin:18px 0 6px;font-size:15px}
.cl-details ul{margin:0;padding-left:20px;line-height:1.65}
.cl-details li{margin:5px 0}
.cl-details p{margin:16px 0 0}
</style>
"""


def groups(notes):
    """[(heading, [bullet, ...]), ...] of one version's notes, in file order."""
    found = []
    for part in re.split(r"^### ", notes, flags=re.M)[1:]:
        heading, _, body = part.partition("\n")
        bullets = [line[2:].strip() for line in body.splitlines() if line.startswith("- ")]
        if bullets:
            found.append((heading.strip(), bullets))
    return found


def bullet(text):
    return re.sub(r"`([^`]+)`", r"<code>\1</code>", escape(text))


def released(changelog, tags):
    """(version, date, summaries, groups) of each released version, newest first."""
    rows = []
    for tag in sorted(tags, key=parse_version, reverse=True):
        version = tag.removeprefix("v")
        notes = section(changelog, version)
        day = re.search(rf"^## \[{re.escape(version)}\] - (\d{{4}}-\d\d-\d\d)$", changelog, re.M)
        summaries = parse_summaries(notes)
        if not day or set(FOLDERS) - set(summaries):
            raise ValueError(f"CHANGELOG.md has no date or not every summary for {version}")
        rows.append((version, day[1], summaries, groups(notes)))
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

    def entry(version, day, summaries, found):
        chips = "".join(f"<span>{text['groups'].get(name, name)} {len(items)}</span>"
                        for name, items in found)
        detail = "".join(
            f"<h3>{escape(name)}</h3>\n<ul>\n"
            + "\n".join(f"<li>{bullet(item)}</li>" for item in items)
            + "\n</ul>\n" for name, items in found)
        return (f'<section class="cl-entry">\n'
                f'<div class="cl-head"><h2 id="v{version}">{version}</h2>'
                f'<time datetime="{day}">{day}</time></div>\n'
                f"<p>{escape(summaries[lang])}</p>\n"
                f'<div class="cl-chips">{chips}</div>\n'
                f'<details class="cl-details"><summary>{text["more"]}</summary>\n{detail}'
                f'<p><a href="{RELEASES}/tag/v{version}" target="_blank" rel="noopener">GitHub Release</a></p>'
                f"</details>\n</section>")

    entries = "\n".join(entry(*row) for row in rows) or f"<p>{text['empty']}</p>"
    head = head.replace("</head>", STYLE + "</head>", 1) if "</head>" in head else head + STYLE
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
