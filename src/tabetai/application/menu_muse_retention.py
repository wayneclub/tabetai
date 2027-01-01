"""Explicit maintenance of newly generated, terminal Muse visual artifacts.

Only the versioned private namespace is discoverable. No legacy run, original
source, result, manifest or cache entry is a reclamation target.
"""
from __future__ import annotations

from contextlib import contextmanager
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import re
import secrets
import stat
from tempfile import mkdtemp
import time

try:
    import fcntl
except ImportError:  # No maintenance without an fd-relative locking platform.
    fcntl = None

NAMESPACE = ".tabetai-menu-muse-runs-v1"
NS_MARKER = "namespace-owner.json"
RUN_MARKER = "run-owner.json"
LOCK = "run-owner.lock"
GRACE_SECONDS = 24 * 60 * 60
MAX_SCAN_ENTRIES = 64
MAX_SCAN_RUNS = 16
MAX_VERIFY_BYTES = 160_000_000
MAX_MARKER_BYTES = 128 * 1024
MAX_RECORD_BYTES = 4 * 1024 * 1024
MAX_MANIFEST_BYTES = 12_000_000
MAX_TILE_BYTES = 8_000_000
MAX_TILES = 72
_RUN = re.compile(r"menu-muse-[0-9a-f]{32}\Z")
_TOKEN = re.compile(r"[0-9a-f]{32}\Z")
_HEX = re.compile(r"[0-9a-f]{64}\Z")
_TILE = re.compile(r"asset-[0-9]{4}\.png\Z")
_NS_SCHEMA = "tabetai-menu-run-namespace-v1"
_RUN_SCHEMA = "tabetai-menu-owned-run-v1"
_RECORDS = ("request.json", "result.json", "translation-pending.json")
_PNG = b"\x89PNG\r\n\x1a\n"


def _supported():
    return (fcntl is not None and hasattr(os, "getuid") and hasattr(os, "O_NOFOLLOW")
            and hasattr(os, "O_DIRECTORY") and os.open in os.supports_dir_fd
            and os.stat in os.supports_dir_fd and os.unlink in os.supports_dir_fd
            and os.mkdir in os.supports_dir_fd and os.rename in os.supports_dir_fd
            and os.scandir in os.supports_fd)


def _check(ok, message="unsafe generated menu retention record"):
    if not ok:
        raise ValueError(message)


def _fields(value, keys):
    _check(type(value) is dict and set(value) == set(keys))
    return value


def _integer(value, low=0, high=2**63-1):
    _check(type(value) is int and low <= value <= high)
    return value


def _timestamp(value):
    _check(type(value) in (int,float) and math.isfinite(value) and value >= 0)
    return value


def _now():
    return _timestamp(time.time())


def _digest(value):
    _check(type(value) is str and _HEX.fullmatch(value))
    return value


def _identity(info):
    return (info.st_dev, info.st_ino)


def _fingerprint(info):
    return (*_identity(info),info.st_size,info.st_mtime_ns,info.st_ctime_ns,
            info.st_mode,info.st_uid,info.st_nlink)


def _private(info, *, directory=False):
    _check((stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode))
           and info.st_uid == os.getuid() and not info.st_mode & 0o077
           and (directory or info.st_nlink == 1))


@contextmanager
def _directory(path):
    """Open the absolute path one component at a time, never through symlinks."""
    root = Path(path)
    _check(root.is_absolute() and ".." not in root.parts, "use an absolute, non-symlink menu run parent")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open("/",flags)
    try:
        for part in root.parts[1:]:
            child = os.open(part,flags,dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


@contextmanager
def _child_directory(fd,name,*,private=True):
    _check(type(name) is str and name not in ("",".","..") and "/" not in name)
    child = os.open(name,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=fd)
    try:
        if private:
            _private(os.fstat(child),directory=True)
        yield child
    finally:
        os.close(child)


def _unique(pairs):
    out={}
    for k,v in pairs:
        _check(k not in out)
        out[k]=v
    return out


def _decode(raw):
    def bad(_):
        raise ValueError("non-finite generated menu record")
    return json.loads(raw.decode("utf-8"),object_pairs_hook=_unique,parse_constant=bad)


def _encoded(value):
    return (json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False)+"\n").encode("utf-8")


def _read_file(fd,name,limit):
    handle=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|getattr(os,"O_NONBLOCK",0),dir_fd=fd)
    with os.fdopen(handle,"rb") as f:
        before=os.fstat(f.fileno());_private(before)
        _check(0 < before.st_size <= limit)
        raw=f.read(limit+1)
        after=os.fstat(f.fileno())
        _check(len(raw)==before.st_size and _fingerprint(before)==_fingerprint(after))
        return raw,before


def _new_file(fd,name,raw):
    handle=os.open(name,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=fd)
    with os.fdopen(handle,"wb") as f:
        f.write(raw);f.flush();os.fsync(f.fileno())


def _replace_marker(fd,value,previous):
    """Private atomic replacement; synchronize the deletion fence before unlink."""
    raw=_encoded(value);_check(len(raw)<=MAX_MARKER_BYTES)
    old,info=_read_file(fd,RUN_MARKER,MAX_MARKER_BYTES)
    _check(_decode(old)==previous)
    name=".run-owner-"+secrets.token_hex(16)+".tmp"
    _new_file(fd,name,raw)
    current=os.stat(RUN_MARKER,dir_fd=fd,follow_symlinks=False)
    _check(_fingerprint(current)==_fingerprint(info))
    os.replace(name,RUN_MARKER,src_dir_fd=fd,dst_dir_fd=fd)
    os.fsync(fd)
    # An interrupted marker write may leave its tiny private temporary file.
    # Maintenance never removes unlisted files.


def _namespace_marker(fd):
    raw,_=_read_file(fd,NS_MARKER,4096)
    marker=_fields(_decode(raw),("schema","id","dev","ino"))
    _check(marker["schema"]==_NS_SCHEMA and type(marker["id"]) is str and _TOKEN.fullmatch(marker["id"]))
    _check((_integer(marker["dev"]),_integer(marker["ino"]))==_identity(os.fstat(fd)))
    return marker


@contextmanager
def _namespace(parent,*,create=False):
    with _directory(parent) as parent_fd:
        fresh=False
        if create:
            try:os.mkdir(NAMESPACE,mode=0o700,dir_fd=parent_fd);fresh=True
            except FileExistsError:pass
        with _child_directory(parent_fd,NAMESPACE) as fd:
            if fresh:
                info=os.fstat(fd)
                marker={"schema":_NS_SCHEMA,"id":secrets.token_hex(16),"dev":info.st_dev,"ino":info.st_ino}
                _new_file(fd,NS_MARKER,_encoded(marker));os.fsync(fd);os.fsync(parent_fd)
            yield fd,_namespace_marker(fd)


def _marker(fd,namespace,name):
    raw,_=_read_file(fd,RUN_MARKER,MAX_MARKER_BYTES)
    marker=_fields(_decode(raw),("schema","namespace_id","name","dev","ino","created_at","updated_at",
        "review_complete","continuation_open","translation_pending","terminal_at","reclaim_state","assets","records"))
    _check(marker["schema"]==_RUN_SCHEMA and marker["namespace_id"]==namespace["id"] and marker["name"]==name)
    _check((_integer(marker["dev"]),_integer(marker["ino"]))==_identity(os.fstat(fd)))
    created,updated=_timestamp(marker["created_at"]),_timestamp(marker["updated_at"])
    _check(created<=updated)
    for field in ("review_complete","continuation_open","translation_pending"):
        _check(type(marker[field]) is bool)
    _check(marker["reclaim_state"] in ("live","reclaiming","reclaimed"))
    if marker["terminal_at"] is not None:
        _check(created<=_timestamp(marker["terminal_at"])<=updated and marker["review_complete"]
               and not marker["continuation_open"] and not marker["translation_pending"])
        records=_fields(marker["records"],_RECORDS)
        for digest in records.values():_digest(digest)
    else:
        _check(marker["records"] is None and marker["reclaim_state"]=="live")
    if marker["assets"] is not None:
        _asset_marker(marker["assets"])
    return marker


def _asset_marker(value):
    _fields(value,("dev","ino","manifest_dev","manifest_ino","manifest_size","manifest_sha256",
                   "run_id","tiles"))
    for key in ("dev","ino","manifest_dev","manifest_ino"):_integer(value[key])
    _integer(value["manifest_size"],1,MAX_MANIFEST_BYTES);_digest(value["manifest_sha256"]);_digest(value["run_id"])
    tiles=value["tiles"];_check(type(tiles) is list and len(tiles)<=MAX_TILES)
    names=set();total=0
    for tile in tiles:
        _fields(tile,("name","sha256","size","dev","ino"))
        name=tile["name"];_check(type(name) is str and _TILE.fullmatch(name) and name not in names)
        names.add(name);_digest(tile["sha256"]);total+=_integer(tile["size"],1,MAX_TILE_BYTES)
        _integer(tile["dev"]);_integer(tile["ino"])
    _check(total<=MAX_VERIFY_BYTES)
    return value


def _manifest(fd):
    raw,info=_read_file(fd,"manifest.json",MAX_MANIFEST_BYTES)
    value=_fields(_decode(raw),("schema","batch_size","source_groups","page_hashes","assets","unprepared_sources","run_id"))
    _check(value["schema"]=="tabetai-menu-muse-assets-v1")
    claimed=_digest(value.pop("run_id"))
    actual=sha256(json.dumps(value,ensure_ascii=False,separators=(",",":"),allow_nan=False).encode()).hexdigest()
    _check(claimed==actual)
    assets=value["assets"];_check(type(assets) is list and len(assets)<=MAX_TILES)
    names=set();entries=[]
    for asset in assets:
        _fields(asset,("filename","content_sha256","evidence"))
        name=asset["filename"]
        _check(type(name) is str and _TILE.fullmatch(name) and name not in names)
        names.add(name);entries.append((name,_digest(asset["content_sha256"])))
    return raw,info,claimed,entries


def create_owned_run(parent):
    """Create a new workflow run; ownership is optional on unsupported storage."""
    parent=Path(parent)
    if _supported():
        try:
            with _namespace(parent,create=True) as (ns,namespace):
                name="menu-muse-"+secrets.token_hex(16)
                os.mkdir(name,mode=0o700,dir_fd=ns)
                with _child_directory(ns,name) as fd:
                    info=os.fstat(fd);now=_now()
                    marker={"schema":_RUN_SCHEMA,"namespace_id":namespace["id"],"name":name,
                        "dev":info.st_dev,"ino":info.st_ino,"created_at":now,"updated_at":now,
                        "review_complete":False,"continuation_open":True,"translation_pending":True,
                        "terminal_at":None,"reclaim_state":"live","assets":None,"records":None}
                    _new_file(fd,LOCK,b"");_new_file(fd,RUN_MARKER,_encoded(marker))
                    os.fsync(fd);os.fsync(ns)
                return parent/NAMESPACE/name
        except (OSError,ValueError):
            # Never adopt or delete an existing namespace or partially prepared path.
            pass
    return Path(mkdtemp(prefix="menu-muse-",dir=parent))


class OwnedRun:
    def __init__(self,fd,marker):
        self.fd=fd;self.marker=marker

    def _update(self,**fields):
        # Clock rollback must not strand an in-flight review or shorten grace.
        now=max(_now(),self.marker["updated_at"])
        if fields.get("terminal_at") is not None:
            fields["terminal_at"]=max(fields["terminal_at"],self.marker["updated_at"])
        marker={**self.marker,**fields,"updated_at":now}
        _replace_marker(self.fd,marker,self.marker)
        self.marker=marker

    def begin(self,operation):
        if self.marker["reclaim_state"]!="live":
            raise ValueError("generated visual assets were reclaimed; restart with menu-prepare")
        if operation in ("prepare","translate_validate"):return
        fields={"terminal_at":None,"records":None,"translation_pending":True}
        if operation in ("continue","finish"):fields["review_complete"]=False
        if operation=="continue":fields["continuation_open"]=True
        try:self._update(**fields)
        except (OSError,ValueError) as exc:
            raise ValueError("cannot reopen owned menu run; restart with menu-prepare") from exc

    def verify_terminal_records(self):
        """Validate an existing completed run before an idempotent retry."""
        try:
            for name,digest in self.marker["records"].items():
                raw,_=_read_file(self.fd,name,MAX_RECORD_BYTES)
                _check(sha256(raw).hexdigest()==digest)
        except (OSError,ValueError,TypeError,AttributeError) as exc:
            raise ValueError("completed menu run changed; restart with menu-prepare") from exc

    def _record(self,**fields):
        try:
            self._update(**fields)
        except (OSError,ValueError,TypeError,RecursionError,OverflowError):
            # A failed optional marker update cannot promote protected evidence.
            pass

    def capture_assets(self):
        try:
            with _child_directory(self.fd,"assets") as assets:
                info=os.fstat(assets);raw,manifest,run_id,entries=_manifest(assets)
                tiles=[]
                for name,digest in entries:
                    item=os.stat(name,dir_fd=assets,follow_symlinks=False);_private(item)
                    tiles.append({"name":name,"sha256":digest,"size":item.st_size,
                                  "dev":item.st_dev,"ino":item.st_ino})
                record=_asset_marker({"dev":info.st_dev,"ino":info.st_ino,
                    "manifest_dev":manifest.st_dev,"manifest_ino":manifest.st_ino,
                    "manifest_size":manifest.st_size,"manifest_sha256":sha256(raw).hexdigest(),
                    "run_id":run_id,"tiles":tiles})
            self._record(assets=record)
        except (OSError,ValueError,TypeError,RecursionError,OverflowError):
            pass

    def delivery(self,continuation):
        self._record(continuation_open=bool(continuation))

    def review(self,complete,*,no_visual=False):
        fields={"review_complete":bool(complete)}
        if no_visual:fields["continuation_open"]=False
        self._record(**fields)

    def localization(self,pending,*,complete,unresolved=()):
        fields={"translation_pending":bool(pending or unresolved)}
        if not complete:fields["review_complete"]=False
        if (complete and not pending and not unresolved and self.marker["review_complete"]
                and not self.marker["continuation_open"]):
            try:
                records={}
                for name in _RECORDS:
                    raw,_=_read_file(self.fd,name,MAX_RECORD_BYTES)
                    value=_decode(raw);_check(type(value) is dict)
                    if name=="translation-pending.json":_check(value=={})
                    records[name]=sha256(raw).hexdigest()
                fields.update(terminal_at=_now(),records=records)
            except (OSError,ValueError,TypeError,RecursionError,OverflowError):
                pass
        self._record(**fields)


@contextmanager
def _locked_at(ns,namespace,name,*,blocking):
    _check(type(name) is str and _RUN.fullmatch(name))
    with _child_directory(ns,name) as fd:
        _marker(fd,namespace,name)
        lock=os.open(LOCK,os.O_RDWR|os.O_NOFOLLOW|getattr(os,"O_NONBLOCK",0),dir_fd=fd)
        try:
            info=os.fstat(lock);_private(info);_check(info.st_size==0)
            fcntl.flock(lock,fcntl.LOCK_EX|(0 if blocking else fcntl.LOCK_NB))
            current=os.stat(LOCK,dir_fd=fd,follow_symlinks=False)
            _check(_fingerprint(info)==_fingerprint(current))
            yield OwnedRun(fd,_marker(fd,namespace,name))
        finally:
            os.close(lock)


@contextmanager
def owned_run(run,operation):
    """Legacy runs keep their existing protocol; owned runs serialize changes."""
    path=Path(run)
    if path.parent.name!=NAMESPACE or not _RUN.fullmatch(path.name):
        yield None
        return
    if not _supported():
        raise ValueError("owned menu run requires a local lock; restart with menu-prepare")
    with _namespace(path.parent.parent) as (ns,namespace):
        with _locked_at(ns,namespace,path.name,blocking=True) as owner:
            owner.begin(operation)
            yield owner


def _verified_tiles(owner,assets):
    record=owner.marker["assets"]
    _check(_identity(os.fstat(assets))==(record["dev"],record["ino"]))
    raw,info,run_id,entries=_manifest(assets)
    _check(_identity(info)==(record["manifest_dev"],record["manifest_ino"]) and
        info.st_size==record["manifest_size"] and sha256(raw).hexdigest()==record["manifest_sha256"]
        and run_id==record["run_id"] and entries==[(t["name"],t["sha256"]) for t in record["tiles"]])
    for name,digest in owner.marker["records"].items():
        data,_=_read_file(owner.fd,name,MAX_RECORD_BYTES)
        _check(sha256(data).hexdigest()==digest)
        if name=="translation-pending.json":_check(_decode(data)=={})
    found=[]
    for tile in record["tiles"]:
        name=tile["name"]
        try:body,info=_read_file(assets,name,MAX_TILE_BYTES)
        except FileNotFoundError:
            _check(owner.marker["reclaim_state"]=="reclaiming")
            continue
        _check(_identity(info)==(tile["dev"],tile["ino"]) and info.st_size==tile["size"]
            and body.startswith(_PNG) and sha256(body).hexdigest()==tile["sha256"])
        found.append((name,info))
    return found


def _skip(report,reason):
    report["skipped"][reason]=report["skipped"].get(reason,0)+1


def _unlink_tile(assets,name,info):
    current=os.stat(name,dir_fd=assets,follow_symlinks=False)
    _check(_fingerprint(info)==_fingerprint(current))
    os.unlink(name,dir_fd=assets)


def _inspect(owner,report,*,apply,now):
    marker=owner.marker;terminal=marker["terminal_at"];record=marker["assets"]
    if marker["reclaim_state"]=="reclaimed":_skip(report,"reclaimed");return
    if terminal is None or not marker["review_complete"] or marker["continuation_open"] or marker["translation_pending"]:
        _skip(report,"active_or_partial");return
    if now<marker["updated_at"] or now-terminal<GRACE_SECONDS:
        _skip(report,"grace");return
    if not record or not record["tiles"]:_skip(report,"no_visual_assets");return
    cost=sum(tile["size"] for tile in record["tiles"])
    if report["verification_budget_bytes"]+cost>MAX_VERIFY_BYTES:_skip(report,"verification_budget");return
    report["verification_budget_bytes"]+=cost
    with _child_directory(owner.fd,"assets") as assets:
        files=_verified_tiles(owner,assets)
        report["eligible_runs"]+=1;report["eligible_files"]+=len(files)
        report["eligible_bytes"]+=sum(info.st_size for _,info in files)
        if not apply:return
        _check(_now()>=max(marker["updated_at"],terminal+GRACE_SECONDS))
        # A durable fence precedes deletion, so an interrupted sweep never reopens
        # visual continuation. Only original matching tile names are retryable.
        if marker["reclaim_state"]=="live":owner._update(reclaim_state="reclaiming")
        for name,info in files:
            _unlink_tile(assets,name,info)
            report["reclaimed_files"]+=1;report["reclaimed_bytes"]+=info.st_size
        os.fsync(assets)
        owner._update(reclaim_state="reclaimed")


def prune_generated(*,parent=None,run=None,apply=False):
    """Dry-run by default; only exactly owned, expired terminal PNGs are eligible."""
    _check((parent is None)!=(run is None),"choose exactly one --parent or --run")
    _check(type(apply) is bool)
    report={"status":"applied" if apply else "dry_run","scanned":0,"scan_limited":False,
        "eligible_runs":0,"eligible_files":0,"eligible_bytes":0,"reclaimed_files":0,
        "reclaimed_bytes":0,"verification_budget_bytes":0,"skipped":{}}
    if os.environ.get("TABETAI_NO_CACHE")=="1" or not _supported():
        report["status"]="disabled";return report
    if run is not None:
        path=Path(run)
        if path.parent.name!=NAMESPACE or not _RUN.fullmatch(path.name):
            _skip(report,"unowned");return report
        parent=path.parent.parent
    now=_now()
    try:
        with _namespace(parent) as (ns,namespace):
            def inspect(name):
                report["scanned"]+=1
                try:
                    with _locked_at(ns,namespace,name,blocking=False) as owner:
                        _inspect(owner,report,apply=apply,now=now)
                except BlockingIOError:_skip(report,"busy")
                except (OSError,ValueError,TypeError,RecursionError,OverflowError):_skip(report,"unsafe_or_changed")
            if run is not None:inspect(path.name)
            else:
                with os.scandir(ns) as entries:
                    for count,entry in enumerate(entries,1):
                        if count>MAX_SCAN_ENTRIES or report["scanned"]>=MAX_SCAN_RUNS:
                            report["scan_limited"]=True;break
                        if _RUN.fullmatch(entry.name):inspect(entry.name)
    except (OSError,ValueError,TypeError,RecursionError,OverflowError):_skip(report,"unowned_namespace")
    return report
