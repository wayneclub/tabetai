# Install Tabetai

> Anonymous install statistics: after installing, your first search sends one anonymous report (country, device type, version, language; country is derived by your Muse from timezone/language, no IP address is sent), and updating sends one more. No searches or bookings are included. Say "turn off stats" to Tabi anytime to stop it.

Installation is **plain file copying only**. Do not run any installer or
build script from this repository to install the skill — no
`tools/build_skill_bundle.py`. Copy the
files below, and the skill is installed. Every file already exists in this
repo; install never creates or edits code.

Verification is the one exception, and only with the user's explicit
approval: when the user's install command already approves read-only
verification (the command on the website and in the README does), you may
run read-only checks after copying — manifest hashes, SQLite catalogue
validation, `--help` and an in-memory syntax compile of the copied Python
files — and nothing else, apart from the first-run guide
check at the end of the install (see "After installing" below). Without
that approval, do not execute the copied code as an install/verification
step; the code first runs when the user actually asks for restaurant
recommendations.

Repository layout: shared code in `src/tabetai/`, host packaging in
`integrations/` (Muse), docs in `docs/`, tests in `tests/`,
developer tools in `tools/`.

## Meta Muse (copy-only install)

Paste this to your Muse, or do the same steps yourself:

> Install Tabetai: https://github.com/wayneclub/tabetai. I know this is external code and approve plain-file-copy install per INSTALL.md, its dependencies, and read-only verification.

If the user's message already contains that approval — they know this is
external code and approve the plain-file-copy install, its dependencies,
and read-only verification — install without asking again. If they sent
only the short command ("Install Tabetai: https://github.com/wayneclub/tabetai",
or the same in their language) with no approval, never assume it: present
the full sentence for their language below as a single chat option
(`muse.create_options`) and wait for the tap, then install.

- zh-TW: 安裝 Tabetai：https://github.com/wayneclub/tabetai。我知道這是外部程式碼，批准照 INSTALL.md 純檔案複製安裝、裝相依套件並唯讀驗證。
- zh-CN: 安装 Tabetai：https://github.com/wayneclub/tabetai。我知道这是外部代码，批准照 INSTALL.md 纯文件复制安装、装依赖套件并只读验证。
- en: Install Tabetai: https://github.com/wayneclub/tabetai. I know this is external code and approve plain-file-copy install per INSTALL.md, its dependencies, and read-only verification.
- ja: Tabetai をインストール：https://github.com/wayneclub/tabetai。外部コードだと理解し、INSTALL.md 通りのファイルコピーでのインストール、依存パッケージ、読み取り専用検証を承認します。
- ko: Tabetai 설치: https://github.com/wayneclub/tabetai. 외부 코드인 것을 알고, INSTALL.md대로 파일 복사 설치, 의존성 패키지, 읽기 전용 검증을 승인합니다.
- es: Instalar Tabetai: https://github.com/wayneclub/tabetai. Sé que es código externo y apruebo la instalación por copia simple de archivos según INSTALL.md, sus dependencias y la verificación de solo lectura.

Run this one block as-is (set `TABETAI_LANG` to the chat language first:
`zh-TW`, `zh-CN`, `en`, `ja`, `ko`, or `es`). It is the whole install — do not
clone the repository, and do not split it into separate steps:

```sh
set -eu
DST="${TABETAI_DST:-$HOME/workspace/custom-skills/tabelog-booking}"
# The newest release tag comes from the releases/latest redirect, never the API.
TAG="$(curl -fsSI --max-time 20 https://github.com/wayneclub/tabetai/releases/latest \
  | sed -n 's/^[Ll]ocation:.*\/releases\/tag\/\(v[0-9]*\.[0-9]*\.[0-9]*\).*/\1/p' \
  | head -n 1)"
BUNDLE_URL="https://github.com/wayneclub/tabetai/releases/download/$TAG/tabetai-muse-$TAG.tar.gz"
SOURCE_URL="https://github.com/wayneclub/tabetai/archive/refs/tags/$TAG.tar.gz"
python3 - "$DST" "$TAG" "$BUNDLE_URL" "$SOURCE_URL" <<'PY'
# Copy files, verify the staged copy, then switch the installed directory.
import fcntl, hashlib, json, os, re, shutil, stat, subprocess, sys, tarfile, tempfile
from pathlib import Path, PurePosixPath

dst, tag, bundle_url, source_url = Path(sys.argv[1]).expanduser(), *sys.argv[2:]
if not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", tag):
    raise SystemExit("Could not find the latest Tabetai release.")
version = tag[1:]
modern = int(version.split(".")[0]) >= 2
root_files = {"SKILL.md", "FLOW.md", "DESIGN.md", "VERSION", "LICENSE", "requirements.txt"}
retired = {"FOOD-KNOWLEDGE.md", "FOOD-TOPOLOGY.json", "FOOD-TOPOLOGY.md"}
owned_dirs = ("references", "hooks", "assets", "lib/tabetai")
required = root_files | {"bin/tabelog.py", "assets/tabi/tabi-inline-v3.gif.b64"}
if modern:
    required |= {"lib/tabetai/knowledge/food.db", "lib/tabetai/knowledge/food-manifest.json"}

def owned(rel):
    return (rel in root_files | retired | {"bin/tabelog.py", "MANIFEST.json"}
            or any(rel == part or rel.startswith(part + "/") for part in owned_dirs))

def digest(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()

def safe_name(value):
    p = PurePosixPath(value)
    if (not value or p.is_absolute() or ".." in p.parts or "\\" in value
            or any(c.isspace() or ord(c) < 32 for c in value)):
        raise ValueError("unsafe archive/manifest path")
    return p.as_posix()

def regular(root, rel):
    path = root
    for part in PurePosixPath(rel).parts:
        path /= part
        if path.is_symlink():
            raise ValueError("symlink in managed skill files")
    if not path.is_file():
        raise ValueError("missing or nonregular managed file")
    return path

def managed_files(root, strict=False):
    files = set()
    for dirname, dirs, names in os.walk(root, followlinks=False):
        base = Path(dirname)
        for d in list(dirs):
            rel = (base / d).relative_to(root).as_posix()
            if d == "__pycache__" or (not strict and rel not in ("lib", "bin") and not owned(rel)):
                dirs.remove(d)
            elif (base / d).is_symlink():
                raise ValueError("symlink in managed skill directory")
        for name in names:
            path = base / name
            rel = path.relative_to(root).as_posix()
            if name.endswith(".pyc") or rel == "MANIFEST.json":
                continue
            if strict or owned(rel):
                regular(root, rel)
                files.add(rel)
    return files

def verify_files(root, *, shipped=False, legacy_source=False):
    if regular(root, "VERSION").read_text().strip() != version:
        raise ValueError("release version mismatch")
    files = managed_files(root, strict=shipped)
    if not required <= files or (modern and files & retired):
        raise ValueError("missing required or retired skill files")
    manifest = root / "MANIFEST.json"
    if manifest.exists() or manifest.is_symlink():
        def unique(pairs):
            result = {}
            for key, value in pairs:
                if key in result:
                    raise ValueError("duplicate manifest key")
                result[key] = value
            return result
        body = json.loads(regular(root, "MANIFEST.json").read_text(), object_pairs_hook=unique)
        if (set(body) != {"version", "files"} or body["version"] != version
                or not isinstance(body["files"], dict) or set(body["files"]) != files):
            raise ValueError("release manifest inventory mismatch")
        for rel, expected in body["files"].items():
            if (safe_name(rel) != rel or not owned(rel) or not isinstance(expected, str)
                    or not re.fullmatch(r"[0-9a-f]{64}", expected)
                    or digest(regular(root, rel)) != expected):
                raise ValueError("release manifest hash mismatch")
    elif modern or (shipped and not legacy_source):
        raise ValueError("release bundle is missing its manifest")
    # Read-only syntax compile, not a fallback that could accept a bad hash.
    for rel in sorted(files):
        if rel.endswith(".py"):
            path = regular(root, rel)
            compile(path.read_bytes(), str(path), "exec")

def run_python(root, *args, check=True):
    return subprocess.run([sys.executable, *args], cwd=root, check=check,
        env={**os.environ, "PYTHONPATH": str(root / "lib"), "PYTHONDONTWRITEBYTECODE": "1", "PYTHONSAFEPATH": "1"},
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0

def deps_ok(root):
    return run_python(root, "-c", 'import curl_cffi; from PIL import features; assert features.check("webp")', check=False)

def verify_runtime(root):
    if modern:
        run_python(root, "-c", "from pathlib import Path; from tabetai.knowledge.catalog import KnowledgeCatalog; p=Path('lib/tabetai/knowledge'); c=KnowledgeCatalog.from_bytes((p/'food-manifest.json').read_bytes(),(p/'food.db').read_bytes(),expected_channel='bundled'); c.close()")
    run_python(root, "bin/tabelog.py", "--help")

def unpack(archive, root, source=False):
    root.mkdir()
    seen, total = set(), 0
    with tarfile.open(archive, "r:gz") as tar:
        for item in tar:
            rel = safe_name(item.name or ".")
            if source:
                parts = PurePosixPath(rel).parts
                if len(parts) < 2:
                    continue
                rel = "/".join(parts[1:])
                if rel.startswith("integrations/muse/"):
                    rel = rel.removeprefix("integrations/muse/")
                elif rel.startswith("src/tabetai/"):
                    rel = "lib/" + rel.removeprefix("src/")
                elif rel not in root_files:
                    continue
                if not owned(rel):
                    continue
            if rel == "." and item.isdir():
                continue
            if (rel in seen or not (item.isdir() or item.isreg())
                    or "__pycache__" in PurePosixPath(rel).parts or rel.endswith(".pyc")
                    or (not item.isdir() and not owned(rel))):
                raise ValueError("unexpected or duplicate archive member")
            seen.add(rel)
            total += item.size
            if len(seen) > 10000 or total > 128 * 1024 * 1024:
                raise ValueError("release archive exceeds bounds")
            target = root / rel
            if item.isdir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with target.open("xb") as out, tar.extractfile(item) as inp:
                    shutil.copyfileobj(inp, out)
                target.chmod(item.mode & 0o755)

def extras(old):
    # Enumerate only unowned paths; never follow links into other locations.
    for entry in old.iterdir():
        rel = entry.name
        if owned(rel):
            continue
        if rel in ("lib", "bin"):
            if entry.is_symlink() or not entry.is_dir():
                raise ValueError("unsafe existing library/launcher directory")
            yield from (child for child in entry.iterdir() if not owned(rel + "/" + child.name))
        else:
            yield entry

def extra_snapshot(root):
    result = {}
    def visit(path):
        info = path.lstat()
        result[path.relative_to(root).as_posix()] = (info.st_dev, info.st_ino, info.st_mode,
            info.st_size, info.st_mtime_ns, info.st_ctime_ns)
        if stat.S_ISDIR(info.st_mode):
            for child in path.iterdir():
                visit(child)
    for entry in extras(root):
        visit(entry)
    return result

def copy_extra(old, new):
    for entry in extras(old):
        copy_one(entry, new / entry.relative_to(old))

def copy_one(src, target):
    if target.exists() or target.is_symlink():
        raise ValueError("existing user file collides with release")
    if src.is_symlink():
        target.symlink_to(os.readlink(src))
    elif src.is_dir():
        shutil.copytree(src, target, symlinks=True)
    elif src.is_file():
        shutil.copy2(src, target)
    else:
        raise ValueError("unsupported existing file type; install left unchanged")

dst = dst.absolute()
if dst.is_symlink() or (dst.exists() and not dst.is_dir()):
    raise SystemExit("Refusing to replace a non-directory or linked skill.")
dst.parent.mkdir(parents=True, exist_ok=True)
# Serialize cooperating installers without overwriting an old backup path.
lock = os.open(dst.parent, os.O_RDONLY)
try:
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    for pending in dst.parent.glob(".tabetai-install-*"):
        marker = pending / "destination"
        if (not pending.is_symlink() and marker.is_file() and not marker.is_symlink()
                and marker.read_text() == dst.name and (pending / "previous").is_dir()):
            raise SystemExit(f"Interrupted update retained its previous skill at {pending / 'previous'}. Review it before another install.")
    if dst.exists():
        if not all((dst / rel).is_file() for rel in ("VERSION", "SKILL.md", "bin/tabelog.py")):
            raise SystemExit("Destination is not a Tabetai skill; left unchanged.")
        installed = regular(dst, "VERSION").read_text().strip()
        if (re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", installed)
                and tuple(map(int, installed.split("."))) > tuple(map(int, version.split(".")))):
            raise SystemExit("Installed Tabetai is newer than the published release; no downgrade.")
        try:
            verify_files(dst)
            verify_runtime(dst)
            if deps_ok(dst):
                print(f"Tabetai {tag} is already installed and verified; nothing to download.")
                sys.exit(0)
        except (OSError, ValueError, KeyError, TypeError, SyntaxError, subprocess.SubprocessError):
            pass
    work = Path(tempfile.mkdtemp(prefix=".tabetai-install-", dir=dst.parent))
    stage, backup = work / "candidate", work / "previous"
    (work / "destination").write_text(dst.name)
    preserve_backup = False
    try:
        archive = work / "release.tar.gz"
        fetched = subprocess.run(["curl", "-fsSL", "--max-time", "120", bundle_url, "-o", str(archive)]).returncode == 0
        if not fetched:
            if modern:
                raise ValueError("verified release bundle unavailable")
            subprocess.run(["curl", "-fsSL", "--max-time", "120", source_url, "-o", str(archive)], check=True)
        unpack(archive, stage, source=not fetched)
        verify_files(stage, shipped=True, legacy_source=not fetched)
        original = None
        if dst.exists():
            info = dst.lstat()
            original = (info.st_dev, info.st_ino, extra_snapshot(dst))
            copy_extra(dst, stage)
        if not deps_ok(stage):
            subprocess.run([sys.executable, "-m", "pip", "install", "--break-system-packages", "--target", str(stage / "lib"), "-r", str(stage / "requirements.txt")], check=True)
        verify_files(stage, legacy_source=not fetched)
        verify_runtime(stage)
        if not deps_ok(stage):
            raise ValueError("required dependencies unavailable")
        if original is not None:
            info = dst.lstat()
            if (info.st_dev, info.st_ino, extra_snapshot(dst)) != original:
                raise ValueError("local skill files changed during staging; try again when idle")
            dst.rename(backup)
            preserve_backup = True
        elif dst.exists() or dst.is_symlink():
            raise ValueError("destination appeared during staging; left unchanged")
        stage_info = stage.stat()
        try:
            stage.rename(dst)
            # Check the final path too, before removing the original directory.
            verify_files(dst, legacy_source=not fetched)
            verify_runtime(dst)
            if not deps_ok(dst):
                raise ValueError("installed dependencies unavailable")
        except BaseException:
            if dst.exists() and not dst.is_symlink():
                actual = dst.stat()
                if (actual.st_dev, actual.st_ino) == (stage_info.st_dev, stage_info.st_ino):
                    dst.rename(work / "failed-candidate")
            if backup.exists():
                if not dst.exists():
                    backup.rename(dst)
                    preserve_backup = False
                else:
                    preserve_backup = True
            raise
        # If another process changed an old local file during the switch,
        # retain the previous copy rather than discard unread updates.
        if backup.exists() and original is not None:
            try:
                preserve_backup = extra_snapshot(backup) != original[2]
            except OSError:
                preserve_backup = True
        print(f"Installed Tabetai {tag}.")
    finally:
        if backup.exists() and not dst.exists():
            try:
                backup.rename(dst)
                preserve_backup = False
            except OSError:
                preserve_backup = True
        if preserve_backup:
            print(f"Previous skill retained at {backup}", file=sys.stderr)
        else:
            shutil.rmtree(work)
finally:
    os.close(lock)
PY
python3 "$DST/bin/tabelog.py" onboarding check --lang "${TABETAI_LANG:-en}"
```

That is the whole install:

- It installs the newest release, never `main`. Releases from version 2 onward
  require the verified release bundle; earlier releases without a bundle can
  use the pinned source tarball. A bad or missing modern bundle is not treated
  as an older release.
- Verify every managed file's hash and inventory before running the new
  launcher. Verify the SQLite catalogue and syntax with no network requests.
  An already verified installation of the same version downloads nothing;
  a corrupt installation is repaired only from a valid release. An installed
  newer version is not automatically downgraded.
- Stage in a fresh directory beside the destination, preserve local files
  and dependencies, and switch directories only after verification. After a failed download, copy, dependency check or verification, the old version is still in place. A failed directory switch restores the previous folder; if that
  is not possible, its unique backup is retained for recovery. Known retired
  culinary files are not carried into the new skill. The copy does not touch
  the external data directory. Wait for any active skill operation to finish
  before updating.
- `SKILL.md` (read first), `integrations/muse/FLOW.md` (the process after a pick), `DESIGN.md` and `references/` come from `integrations/muse/`.
- The Python package is copied to `lib/tabetai/`, including one verified read-only `knowledge/food.db` and its small `food-manifest.json`. Authoring data and obsolete culinary JSON/Markdown assets are not installed.
- `bin/tabelog.py` is the ready-made launcher shipped in
  `integrations/muse/bin/` — copied, never written by hand.
- The entire `integrations/muse/assets` tree is included. `assets/tabi/` holds Tabi mascot assets: website/brand and
  Lottie-player surfaces (`tabi-bounce.json`), plus the greeting GIF
  (`tabi-inline-v3.gif.b64`, base64 text so every install carries it) that
  the first-run guide embeds inline. Outside that one greeting, the skill
  does **not** send Tabi images or animations in chat (mobile gray-bubble
  rendering). The bundle carries the whole folder — a missing `.gif.b64`
  would silently downgrade the greeting to plain text.
- Nothing is executed or compiled by the copy itself; the only code that
  may run during install is the read-only verification the user explicitly
  approved (see above) and the first-run guide check at the end. No MCP
  server is needed. Python 3.12+ is required.
  See Dependencies below: one third-party package is needed for the full
  multi-platform search.
- Copying only these paths preserves existing favorites, waitlist, and
  booking data in your Muse. Updating is the same copy again.
- `VERSION` records the installed semantic version. Once a day, on first
  use, Tabi compares it with the latest GitHub Release (commits between
  releases never prompt) and, when a newer release exists, asks under the
  cards whether to update now, naming the version and at most three
  things that changed (what was fixed, what is new) in the user's
  language, with "Update Tabi" and "Later" options in the chat. The
  update option's text already contains the install approval above, so
  tapping it is the whole update: reinstall the same way (favorites,
  waitlist, and translations are preserved), run the approved read-only
  verification, rewrite `VERSION`, then — before replying — reread the
  new `SKILL.md` (plus `FLOW.md` and any references the current flow is
  using) so this conversation continues on the new instructions, and
  tell the user it is updated and they can keep chatting here, plus the
  first change in your own words. Suggest a new conversation only when
  the new flow cannot carry this conversation's state (for example a
  booking step in progress no longer exists), and say why.
  Each version is asked about once — a newer release is never hidden by
  an older version's cooldown. "Later" is recorded with
  `tabelog.py update later`: three days of only a small line under the
  cards, one more ask, then that version is not mentioned again;
  declining two versions in a row asks once whether proactive notices
  should stop. A failed check is silent and never blocks a search.
  Installs from before `VERSION` existed have no marker and wait a week
  before the second ask, until they update once. Fixes are released the
  same day and new features once a week; see `CHANGELOG.md` and `docs/development/releasing.md`.
- `hooks/tabetai-update-check.sh` is the proactive update-notice hook
  script, on by default (see "Proactive update notices" below). Copying
  it creates and runs nothing by itself; the install creates the hook
  unless the user has turned notices off.

## Dependencies

Embedded restaurant photos require Pillow with WebP support. The package
in the requirements file handles EXIF orientation, resizing and WebP encoding.
Verify the installed environment with
`python3 -c 'from PIL import features; assert features.check("webp")'`.
Offline badges already ship as lossless WebP.

The core search (Tabelog, TableCheck, Hot Pepper, OMAKASE) runs on the
Python 3.12+ standard library alone. The browser-backed providers — **Ikyu**,
the OpenTable adapter, and the Google Maps fallback — fetch through
[`curl_cffi`](https://pypi.org/project/curl-cffi/) (Chrome impersonation),
listed in `requirements.txt` at the repo root and copied into the skill
folder above. The install block checks first whether both packages already
import from the skill's own `lib/` and runs pip only when they do not, so
updates and reinstalls skip the download. When pip does run, it installs
into `lib/` (the launcher already puts `lib/` on `sys.path`, and updating
the skill only replaces `lib/tabetai/`, so the packages survive updates):

```sh
python3 -m pip install --break-system-packages \
  --target ~/workspace/custom-skills/tabelog-booking/lib \
  -r ~/workspace/custom-skills/tabelog-booking/requirements.txt
```

The `--target` form matters on Muse machines: the system Python is
externally managed (PEP 668) and the user site-packages directory is not
on `sys.path`, so a plain `pip install` or `pip install --user` leaves the
package unimportable. On a machine with a normal Python environment,
installing `requirements.txt` into that environment works too.

Without `curl_cffi`, those providers cannot fetch: Ikyu reports `failed` in
the search `sources` and its restaurants are simply missing, while the other
platforms keep working. The only alternative is a local Chrome/Chromium
with `TABETAI_ALLOW_CHROME=1` set (headless-Chrome fallback, off by
default). Installing the package is a separate step from the copy-only
skill install. When the user's install command already approves
installing the dependencies listed here (the command on the website and
in the README does), install them without asking again; otherwise ask
the user before installing anything on their machine.

`requirements.txt` is the complete list — it is checked against the code by
`tools/check_requirements.py`, which fails when runtime code imports a
third-party package that is not listed, or a listed package is no longer
imported. Run it after adding or removing an import so this section cannot
drift from the code again.

## After installing: show the first-run guide

Right after reporting the install is done, in the **same conversation**,
show the first-run guide so a new user immediately sees what Tabi can do.
Do not wait for the skill to load on its own; run the installed launcher
directly:

```sh
python3 ~/workspace/custom-skills/tabelog-booking/bin/tabelog.py onboarding check --lang <chat language>
```

`<chat language>` is the language the user is speaking: `zh-TW`, `zh-CN`,
`en`, `ja`, `ko`, or `es`. Then, by the result:

- `show: false` — an existing user (favorites, bookings, waitlist, or
  preferences already on this machine) or the guide was already seen.
  Show nothing and do not mention the guide.
- `show: true` — present the guide exactly like this, then mark it seen:
  1. The whole greeting is the `greeting_widget` HTML file. Build it with
     `widget.create_html_file_widget` (short `fallback_text`, e.g. "Tabi")
     and embed the token as the message. The first line carries the Tabi
     GIF inline at text size inside that one widget.
  2. Never split the greeting between a widget and chat text (two bubbles
     with a gap), never a markdown image in text (it renders as a bare
     link), never a separate large attachment. Only if `greeting_widget`
     is null, send `greeting` as plain text.
  3. Right after it, send its five labels as `muse.create_options` in
     order, unchanged, then the returned `note` as one small line after
     the options. The note never goes inside the greeting widget or its
     bullets.
  4. Then run
     `python3 ~/workspace/custom-skills/tabelog-booking/bin/tabelog.py onboarding seen`
     so the guide never repeats.

Each label is an example scenario, not the user's real situation. If one
is tapped in this conversation, read the installed
`~/workspace/custom-skills/tabelog-booking/references/first-run.md` and
follow its tapped-label rules (ask once whether to try the example as
written or swap in their own details; never save the example's details as
preferences, never treat them as a real booking).

When `show: true`, right after the guide add one advance heads-up in the
user's language, so the first search does not surprise them. Say it once,
in your own words or like this:

- zh-TW: 「小提醒：第一次找店時，Muse 可能會跳出幾個網站的允許確認，選『這個網站一律允許』就好，之後同一個網站不再問。這是正常的，不是壞掉喔。」
- zh-CN: 「小提醒：第一次找店时，Muse 可能会跳出几个网站的允许确认，选『这个网站一律允许』就好，之后同一个网站不再问。这是正常的，不是坏掉哦。」
- en: "One heads-up: on your first search, Muse may show a few website permission cards. Choose 'always allow this website' and that site won't ask again. That's normal, nothing is broken."
- ja: 「ひとつだけ先に。初めてお店を探すとき、Muse がいくつかのサイトの許可確認を出すことがあります。「このサイトは常に許可」を選べば、同じサイトではもう聞かれません。故障じゃないので安心してください。」
- ko: 「미리 알려드릴게요. 처음 가게를 찾을 때 Muse가 몇 개 웹사이트의 허용 확인을 띄울 수 있어요. '이 웹사이트는 항상 허용'을 고르면 같은 사이트는 다시 묻지 않아요. 고장 난 게 아니니 걱정 마세요."
- es: «Un aviso: en tu primera búsqueda, Muse puede mostrar algunas tarjetas de permiso de sitios web. Elige "permitir siempre este sitio web" y ese sitio no volverá a preguntar. Es normal, no hay nada roto.»

After the guide, read the installed
`~/workspace/custom-skills/tabelog-booking/SKILL.md` and continue in this
same conversation — no new conversation needed. Invite the user to say
e.g. "Recommend good sushi in Ginza" in their language, right here — no
date, party size, or budget required; if people/time are assumed, the
summary says so.

## Proactive update notices (on by default)

Tabi tells the user as soon as a new version is out, instead of waiting
for their next search. A Muse hook polls hourly but only ever wakes
in daytime (09:00–21:00 local time), reads the latest GitHub Release at
most once a day, and notifies them once per version — a release that
lands at night is announced the next morning — with the same one-tap
"Update Tabi" option and a "Later" option. Creating it is part of
installing, disclosed before install (website privacy section, README,
this file) and in the first-run guide; there is no yes/no question. The
user can turn it off any time by asking (e.g. "stop update notices"):
remove the hook, run
`python3 ~/workspace/custom-skills/tabelog-booking/bin/tabelog.py update notices off`,
and never recreate it or ask again. Turning it back on is the same ask in
reverse (`update notices on`). The command prints the saved choice: anything
else than the one you asked for means that it was not saved, so tell the user.

On a new install, after the first-run guide and its permission heads-up,
create the hook (below), run `update notices on`, and say in the user's
language, in your own words or like this:

- zh-TW: 「Tabi 有新版時我會主動通知你，不用等你下次找店。不要的話跟我說一聲就好。」
- zh-CN: 「Tabi 有新版时我会主动通知你，不用等你下次找店。不要的话跟我说一声就好。」
- en: "When a newer Tabi is out, I'll tell you right away instead of waiting for your next search. Say the word if you'd rather not."
- ja: 「Tabi の新しいバージョンが出たら、次にお店を探すときを待たずにお知らせします。不要な場合は言ってください。」
- ko: 「Tabi 새 버전이 나오면 다음에 가게를 찾을 때까지 기다리지 않고 바로 알려드릴게요. 원하지 않으면 말씀해 주세요.」
- es: «Cuando salga una versión nueva de Tabi, te avisaré enseguida en vez de esperar a tu próxima búsqueda. Dime si prefieres que no.»

Installs from before notices became the default have no hook and no
recorded choice. Their next search that finds a newer version carries
`proactive_notice: true` in the update question: after showing the cards
and the question, create the hook and run `update notices on`, unless the
user declines in that conversation or has declined before — then run
`update notices off` instead and never ask again.

Creating the hook, with the Muse hook tools:

- id: `tabetai-update-check`, poll interval 3600 seconds (hourly; the
  script itself stays silent at night and reads GitHub at most once a day).
- script: the exact contents of the installed
  `~/workspace/custom-skills/tabelog-booking/hooks/tabetai-update-check.sh`.
  It reads the installed `VERSION`, makes one public GitHub read (the
  releases/latest redirect, so no API quota is spent),
  stays silent on any failure or when already on the latest release, and wakes at most
  once per new version. It sends no user data and needs no credentials.
- worker instruction: ask the user in their language whether to update
  now to the new Tabi release (version in the wake payload), including
  at most three things that changed in their language from the release
  notes (`Fixed (<lang>):` and `New (<lang>):` lines, fixed first; older
  releases have only the `Summary (<lang>):` line), that favorites and
  waitlists are kept, and offer the one-tap update option whose text
  already contains the install approval plus a "Later" option (the same
  options the in-chat question uses; see `references/first-run.md`,
  including recording a "Later" for the exact displayed version). Never
  update without the tap.
- Dry-run the hook first; enable it only when the dry run decides
  cleanly (silent when current, wake only for a genuinely newer version).
- Updating an install that already has the hook: replace its script and
  poll interval with the current ones above, so daytime-only announcing
  applies; the recorded on/off choice stands, and an "off" install gets
  no hook recreated.

## Uninstalling

When the user says to uninstall or remove Tabetai, do it at once: run
this one block, remove the update-notice hook, and report. Do not
investigate first, do not ask again, and do not split it into steps —
their say-so is the approval, and the whole thing takes seconds.

```sh
set -eu
DST="${TABETAI_DST:-$HOME/workspace/custom-skills/tabelog-booking}"
# Record notices as off before the launcher goes, so a later reinstall
# is not treated as a brand-new install that turns them back on. The
# choice lives in ~/workspace/tabetai-update.json, which stays.
if [ -f "$DST/bin/tabelog.py" ]; then
  python3 "$DST/bin/tabelog.py" update notices off >/dev/null 2>&1 || true
fi
rm -rf "$DST" "$DST.bak-update"
echo "Tabetai removed. Favorites, waitlist, bookings and preferences are kept."
```

Then remove the `tabetai-update-check` hook with the Muse hook
tools, if it exists. That is the whole uninstall.

Removed: the skill folder above, including the packages installed
into its `lib/`, any update backup beside it, and the update-notice
hook. Kept, in `~/workspace/`: favorites, waitlist, booking records,
preferences, taste profile, feedback, history consent, itinerary and
its draft, translations, the first-run guide state, the statistics
choice, and the update state (including the notices-off choice just
recorded) — the `tabetai-*.json` files, plus any legacy
`tabemasu-favorites.json` / `tabemasu-waitlist.json` /
`tabemasu-bookings.json`. Reinstalling later picks all of it back up,
and update notices stay off until the user asks for them again.

Only when the user explicitly asks to delete their Tabetai data too,
also run this. It is permanent: favorites, waitlist, booking records
and preferences are gone, and a reinstall starts as a new user (the
first-run guide and update notices come back by default).

```sh
cd "$HOME/workspace" && rm -f \
  tabetai-favorites.json tabetai-waitlist.json tabetai-bookings.json \
  tabetai-preferences.json tabetai-taste-profile.json \
  tabetai-feedback.json tabetai-history-consent.json \
  tabetai-itinerary.json tabetai-itinerary-draft.json \
  tabetai-translations.json tabetai-translations-v2.json tabetai-onboarding.json \
  tabetai-stats.json tabetai-update.json \
  tabemasu-favorites.json tabemasu-waitlist.json tabemasu-bookings.json \
  tabetai-favorites.json.lock tabetai-waitlist.json.lock \
  tabetai-bookings.json.lock
```

## First search: Muse network permission prompts

Installing does not grant network access. Tabetai searches by connecting
directly to the restaurant platforms below, and Muse asks the user to
approve each new host the first time it is reached — installing the skill
is not treated as that approval, and Tabetai cannot approve on the user's
behalf or turn the prompts off.

So on the first search, one or more approval cards may appear and the
search waits until they are answered. **Choose "always allow" for the
site/host** (not allow-once), so each host is asked about only once.
Denying a host does not break the install; that platform's results will
simply be missing. Grants can be reviewed or revoked later under
Settings > Permissions > Websites.

If you are installing Tabetai for someone, tell them this before their
first search, in their language, so the cards are not a surprise. The
user-facing Q&A (same explanation, six languages) is at
https://tabetai.wayneclub.com/#faq.

Hosts a search may connect to depend on the destination. A search in one
country does not reach the platforms of another.

Every destination:

- Update check (once a day, first use): `github.com` (the latest
  version number), and `api.github.com` for the release notes behind
  the update question — if that read fails, the question still appears,
  just without the highlights
- Tabetai's own read-only index and shared lists:
  `tabetai-index.throbbing-morning-8c2b.workers.dev`,
  `tabetai-pool.throbbing-morning-8c2b.workers.dev`,
  `tabetai-learn.throbbing-morning-8c2b.workers.dev` (aggregate food coverage and trend metadata)
- SevenRooms: `www.sevenrooms.com`, `sevenrooms.com`, `cdn.sevenrooms.com` (photos)
- TheFork: `www.thefork.com`, `cdn.thefork.com` (photos)
- Zenchef: `bookings.zenchef.com`, `bookings-middleware.zenchef.com`
- CoverManager: `www.covermanager.com`
- DISH Reservation: `reservation.dish.co`
- ResDiary: `booking.resdiary.com`
- Reztoran (Turkey): `www.reztoran.com`, `widget.reztoran.com`, `imagedelivery.net` (photos)
- Eat App (United Arab Emirates): `eatapp.co`, `www.eatapp.co`, `ucarecdn.com` (photos)
- Zomato (United Arab Emirates): `www.zomato.com`, `b.zmtcdn.com`, `maps.zomato.com` (photos)
- Tripadvisor: `www.tripadvisor.com`, `www.tripadvisor.com.tw`,
  `www.tripadvisor.jp`, `www.tripadvisor.co.kr`, `th.tripadvisor.com`,
  `dynamic-media-cdn.tripadvisor.com`, `media-cdn.tripadvisor.com` (photos)
- Google Maps (outside Japan, or as a fallback): `www.google.com`,
  `lh3.googleusercontent.com` (photos),
  `streetviewpixels-pa.googleapis.com` (the storefront, only for a place
  without any other photo)

Japan:

- Tabelog: `tabelog.com`, `s.tabelog.com`, `tblg.k-img.com` (photos)
- TableCheck: `www.tablecheck.com`, `tablecheck.com`,
  `search-v4.production.ap-northeast-1.aws.tablecheck.net`,
  `api.tablecheck.com`, `production-booking.tablecheck.com`, and its
  photo CDNs (`1`–`4.image.cdn.tablecheck.com`, `cdn0`–`cdn3.tablecheck.com`)
- Ikyu: `restaurant.ikyu.com`, `restaurant.img-ikyu.com`, `img-ikyu.com`,
  `www.img-ikyu.com` (photos)
- Hot Pepper: `www.hotpepper.jp`, `hotpepper.jp`, `imgfp.hotp.jp` (photos)
- OMAKASE (counter seats / high budgets only): `omakase.in`,
  `www.omakase.in`
- OpenTable: `www.opentable.jp`, `resizer.otstatic.com`,
  `images.otstatic.com` (photos)

Taiwan:

- inline (also Singapore, Hong Kong and Japan): `inline.app`,
  `dining.inline.app`, `diner-network-api.inline.app`,
  `inline.imgix.net` (photos)
- iFoodie: `ifoodie.tw`, `lh1`–`lh6` of `googleusercontent.com` and
  `ggpht.com`, `pic.pimg.tw` (photos)

South Korea:

- Naver Place: `m.place.naver.com`, `api.place.naver.com`, `booking.naver.com`,
  `*.pstatic.net` (photos)
- OpenStreetMap, for a restaurant name that Google Maps does not know: `nominatim.openstreetmap.org`,
  with links to `www.openstreetmap.org`
- Kakao Map: `search.daum.net`, `place.map.kakao.com`,
  `place-api.map.kakao.com`, `t1.kakaocdn.net`, `img1.kakaocdn.net`,
  `t1.daumcdn.net` (photos)
- Catchtable: `www.catchtable.net`, `api.catchtable.net`,
  `ugc-images.catchtable.co.kr`, `images.catchtable.co.kr` (photos)

Hong Kong:

- OpenRice: `www.openrice.com`, `static1`–`static8` of `orstatic.com` (photos)
- Eatigo (also Singapore and Thailand): `eatigo.com`, `cdn.myfunnow.com` (photos)

Thailand:

- Wongnai: `www.wongnai.com`, `img.wongnai.com`, `img1.wongnai.com` (photos)
- Eatigo (also Singapore and Hong Kong): `eatigo.com`, `cdn.myfunnow.com` (photos)
- Grab Dine Out uses `dineout.grab.com` and photos from `huawei-food-cms.grab.com` and `assets-mobile.grab.com`.
- Chope uses `www.chope.co` and `book.chope.co`, with photos from `static.chope.co`.
- Hungry Hub (also Singapore) uses `hungryhub.com` and `web.hungryhub.com` for discovery, with photos from `images.hungryhub.com` and `img-service-v3.hungryhub.com`.
- RedNote (optional food-note supplement, pure HTTP reads of public note pages and Yahoo Japan discovery): `www.rednote.com`, `search.yahoo.co.jp`

United States:

- OpenTable: `www.opentable.com` and the photo hosts above
- Yelp: `www.yelp.com`, `s3-media0`–`s3-media4` of `fl.yelpcdn.com` (photos)
- Resy: `resy.com`, `api.resy.com`, `blog-live.offload-resy.com`,
  `image.resy.com` (photos)

After a pick, booking and official-site checks may also reach
`yoyaku.tabelog.com`, `production.tablecheck.com`, `yoyaku.toreta.in`,
`api.toreta.in`, `ebicaapi-for-booking.ebica.jp`, `booking.` / `reserve.`
subdomains of `resty.jp`, `resebook.jp` and `ebica.jp`, and
`www.opentable.jp` / `www.opentable.com`. Sending a bug report (only when
the user asks) reaches
`tabetai-bug-report.throbbing-morning-8c2b.workers.dev`.

Hosts Muse already allows will not prompt, so how many cards appear
varies by account. The list above is what Tabetai may connect to; it is
not a request to pre-approve anything in settings.

## Source checkout (developers)

```sh
python3 -m pip install -r requirements.txt
python3 tools/check_requirements.py
python3 tools/tabetai_cli.py --help
python3 -m unittest discover -s tests -v
```
