"""Turn the [Unreleased] notes into a version: CHANGELOG.md, VERSION and the text of the GitHub Release.

    python3 tools/release.py auto|fix|feature|breaking|current --notes notes.md

`current` releases the version already in VERSION, for the first release or one that stopped half way.
`auto` picks the kind from the commits since the last release. It prints no version when nothing is due.
It changes files only. `.github/workflows/release.yml` tests, commits and publishes them."""

import argparse
from datetime import date
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tabetai.application.update_check import NOTICE, parse_highlights, parse_summaries, parse_version  # noqa: E402

PARTS = {"breaking": 0, "feature": 1, "fix": 2}
CHANGES = re.compile(r"^### (?:Added|Changed|Fixed|Removed|Security)\n+- ", re.M)
UNRELEASED = "## [Unreleased]\n"
COMMIT = re.compile(r"(\w+)(?:\([^)]*\))?(!)?: ")
KINDS = {"feat": "feature", "fix": "fix", "perf": "fix", "revert": "fix"}
SHIPPED = ("src", "integrations", "requirements.txt", "INSTALL.md")  # The website is published on every push instead.
FEATURE_DAY = 1  # Tuesday. New features come once a week, so that users are not told of an update every day.


def next_version(text, kind):
    version = parse_version(text)
    if not version:
        raise ValueError(f"VERSION is not a version: {text!r}")
    if kind == "current":
        return ".".join(map(str, version))
    part = PARTS[kind]
    return ".".join(map(str, (*version[:part], version[part] + 1, *(0,) * (2 - part))))


def kind_of(messages):
    """The kind of release that these commit messages ask for. None when users notice none of them."""
    kinds = set()
    for message in messages:
        found = COMMIT.match(message.strip())
        if (found and found[2]) or re.search(r"^BREAKING[ -]CHANGE: ", message, re.M):
            kinds.add("breaking")
        elif found:
            kinds.add(KINDS.get(found[1]))
        elif message.strip().startswith('Revert "'):  # the title that git writes
            kinds.add("fix")
    return next((kind for kind in PARTS if kind in kinds), None)


def section(changelog, title):
    """The text under one `## [title]` heading."""
    found = re.search(rf"^## \[{re.escape(title)}\][^\n]*\n(.*?)(?=^## \[|\Z)", changelog, re.M | re.S)
    if not found:
        raise ValueError(f"CHANGELOG.md has no section [{title}]")
    return re.sub(r"<!--.*?-->\n*", "", found[1], flags=re.S).strip()


def format_release_notes(notes):
    """Keep the release page English-only while preserving raw-body locale metadata."""
    def languages(text):
        highlights = parse_highlights(text)
        return set(parse_summaries(text)) | set(highlights["fixed"]) | set(highlights["new"])

    visible, localized = [], []
    for line in notes.splitlines():
        # Use the installed update reader's parsers, including their accepted
        # spacing and locales, rather than introduce another metadata syntax.
        if languages(line) - {"en"}:
            if any(delimiter in line for delimiter in ("<!--", "-->", "--!>")):
                raise ValueError("Localized release metadata contains an HTML comment delimiter")
            localized.append(line)
        else:
            visible.append(line)
    text = "\n".join(visible).rstrip()
    if languages(text) - {"en"}:
        raise ValueError("Localized release metadata must use single lines")
    rendered = text
    if localized:
        rendered += "\n\n<!-- tabetai-update-locales-v1\n" + "\n".join(localized) + "\n-->"
    if (parse_summaries(rendered) != parse_summaries(notes)
            or parse_highlights(rendered) != parse_highlights(notes)):
        raise ValueError("Release formatting changed localized update metadata")
    return rendered


def check(notes):
    if not CHANGES.search(notes):
        raise ValueError("The notes list no change under Added, Changed, Fixed, Removed or Security")
    missing = [lang for lang in NOTICE if lang not in parse_summaries(notes)]
    if missing:
        raise ValueError("The notes have no `Summary (<lang>):` line for " + ", ".join(missing))
    # Validate the final release presentation before prepare() changes either file.
    format_release_notes(notes)


def prepare(root, kind, today):
    """Write the files of the next version. Returns the version and its notes. Bad notes change nothing."""
    version_file, changelog_file = root / "VERSION", root / "CHANGELOG.md"
    changelog = changelog_file.read_text(encoding="utf-8")
    version = next_version(version_file.read_text(encoding="utf-8").strip(), kind)
    notes = section(changelog, version if kind == "current" else "Unreleased")
    check(notes)
    if kind != "current":
        if f"## [{version}]" in changelog:
            raise ValueError(f"CHANGELOG.md already has {version}")
        start = changelog.index(UNRELEASED)
        after = changelog.find("\n## [", start)
        guide = re.search(r"<!--.*?-->\n", changelog[start:after], re.S)  # how to write the next notes
        rest = changelog[after:] if after >= 0 else "\n"
        changelog_file.write_text(
            f"{changelog[:start]}{UNRELEASED}\n{guide[0] + chr(10) if guide else ""}## [{version}] - {today}\n\n{notes}\n{rest}", encoding="utf-8")
        version_file.write_text(version + "\n", encoding="utf-8")
    return version, notes


def prepared_release(root, version):
    """Recover the exact previously committed release, not later main bytes."""
    def git(*args):
        return subprocess.run(["git", "-C", str(root), *args], check=True,
                              capture_output=True, text=True).stdout

    target = git("log", "-1", "--format=%H", "--", "VERSION").strip()
    if not re.fullmatch(r"[0-9a-f]{40}", target) or git("show", f"{target}:VERSION").strip() != version:
        raise ValueError("The prepared release does not match VERSION")
    notes = section(git("show", f"{target}:CHANGELOG.md"), version)
    check(notes)
    return target, notes


def automatic(root, today, scheduled):
    """The kind to release now, or None, and why. A scheduled run keeps new features for FEATURE_DAY."""
    def git(*args):
        return subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, text=True).stdout

    tag = "v" + next_version((root / "VERSION").read_text(encoding="utf-8").strip(), "current")
    if not git("tag", "--list", tag).strip():
        return "current", f"{tag} was prepared but not published"
    log = git("log", "-z", "--full-history", "--no-merges", "--format=%H %B", f"{tag}..HEAD", "--", *SHIPPED)
    commits = dict(entry.split(" ", 1) for entry in log.split("\0") if entry)
    # Newest first, so that undoing an undo brings the change back.
    for commit, message in list(commits.items()):
        undone = re.search(r"^This reverts commit ([0-9a-f]{40})", message, re.M)
        if commit in commits and undone and undone[1] in commits:
            del commits[commit], commits[undone[1]]
    kind = kind_of(commits.values())
    if not kind:
        return None, f"Users would notice nothing new since {tag}"
    if kind == "breaking":
        raise ValueError(f"A commit since {tag} is a breaking change. Release it by hand")
    if kind == "feature" and scheduled and today.weekday() != FEATURE_DAY:
        return None, "New features wait for the weekly release"
    if not CHANGES.search(section((root / "CHANGELOG.md").read_text(encoding="utf-8"), "Unreleased")):
        titles = [message.splitlines()[0] for message in commits.values() if kind_of([message])]
        raise ValueError("[Unreleased] in CHANGELOG.md is empty, but users would notice: " + "; ".join(titles))
    # Neither stops the release: a line may cover several commits, and a summary may still be right.
    noted = git("log", "--format=%H", f"{tag}..HEAD", "--", "CHANGELOG.md").split()
    silent = [message.splitlines()[0] for commit, message in commits.items() if commit not in noted and kind_of([message])]
    if silent:
        print("Check the notes. These commits did not change CHANGELOG.md: " + "; ".join(silent), file=sys.stderr)
    newest = [git("log", "-1", "--format=%H", "-G", line, f"{tag}..HEAD", "--", "CHANGELOG.md").strip()
              for line in ("^- ", r"^Summary \(")]
    if newest[0] and (not newest[1] or noted.index(newest[0]) < noted.index(newest[1])):
        print("Check the `Summary` lines. The list changed after them.", file=sys.stderr)
    return kind, f"The commits since {tag} ask for a {kind} release"


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("kind", choices=["auto", *PARTS, "current"])
    parser.add_argument("--scheduled", action="store_true", help="with auto: keep new features for the weekly release")
    parser.add_argument("--notes", required=True, type=Path, help="where to write the text of the GitHub Release")
    parser.add_argument("--recovery-target", type=Path, help="write the exact prepared commit for a recovered release, otherwise empty")
    args = parser.parse_args()
    try:
        kind = args.kind
        if kind == "auto":
            kind, reason = automatic(ROOT, date.today(), args.scheduled)
            print(reason, file=sys.stderr)
            if not kind:
                return
        target = ""
        if kind == "current":
            version = next_version((ROOT / "VERSION").read_text(encoding="utf-8").strip(), kind)
            target, notes = prepared_release(ROOT, version)
        else:
            version, notes = prepare(ROOT, kind, date.today().isoformat())
    except (ValueError, subprocess.CalledProcessError) as error:
        sys.exit(f"Not released. {error}.")
    args.notes.write_text(format_release_notes(notes) + "\n", encoding="utf-8")
    if args.recovery_target:
        args.recovery_target.write_text(target + "\n", encoding="utf-8")
    print(version)


if __name__ == "__main__":
    main()
