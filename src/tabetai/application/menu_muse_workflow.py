"""On-demand menu handoff: one selected restaurant, no model invocation."""
from __future__ import annotations

import hashlib
import json
import math
import time
import os
import stat
from pathlib import Path
import re
from urllib.parse import urlsplit

from tabetai.application.menu_muse_assets import prepare_menu_muse_assets, continue_menu_muse_assets
from tabetai.application.menu_muse_refresh import MenuImageRefresh
from tabetai.application.menu_muse_retention import create_owned_run, owned_run
from tabetai.application.menu_muse_scope import schedule_groups, source_scope
from tabetai.application.menu_muse_cache import (
    MenuAsset, MenuMuseRequest, MenuMuseCache, validate_muse_menu,
    TRANSLATABLE_FIELDS, TRANSLATION_FIELDS, recognition_item,
)
from tabetai.localization.menu_translation import canonical_locale, exact_food_label, exact_text, locale_matches
from tabetai.domain.values import full_menu_items
from tabetai.domain.platforms import MAP_SOURCE
from tabetai.storage.private_file import save

MAX_JSON = 4 * 1024 * 1024
MAX_SOURCES = 16
MAX_BYTES = 12 * 1024 * 1024
CONTRACT = "muse-menu-v2"
TRANSLATION_POLICY = "menu-text-v5"
MAX_TRANSLATION_FIELDS = 100
MAX_TRANSLATION_CHARS = 12_000
MAX_TRANSLATION_BYTES = 64_000


def parse_menu_json(raw, *, limit=MAX_JSON):
    """Reject ambiguous, non-finite and invalid Unicode JSON before any write."""
    def unique(pairs):
        out={}
        for key,value in pairs:
            if key in out: raise ValueError("duplicate menu JSON field")
            out[key]=value
        return out
    def nonfinite(_):
        raise ValueError("non-finite menu JSON value")
    try:
        if len(raw if isinstance(raw,bytes) else raw.encode("utf-8"))>limit:
            raise ValueError("menu response exceeds bound")
        result=json.loads(raw,object_pairs_hook=unique,parse_constant=nonfinite)
        json.dumps(result,ensure_ascii=False,allow_nan=False).encode("utf-8")
        return result
    except (TypeError,UnicodeError,RecursionError,OverflowError) as error:
        raise ValueError("invalid menu JSON") from error


def _read(path):
    path=Path(path)
    if path.is_symlink() or not path.is_file() or path.stat().st_size>MAX_JSON:
        raise ValueError("invalid local menu run record")
    return parse_menu_json(path.read_bytes())


def _url(value):
    if not isinstance(value,str) or not value or len(value)>2048: return None
    try:
        p=urlsplit(value)
        return value if p.scheme=="https" and p.hostname and not p.username and not p.password and p.port in (None,443) and not p.fragment else None
    except ValueError: return None


def select(summary,index):
    if type(index) is not int or index<1: raise ValueError("select exactly one restaurant rank")
    rows=(summary.get("restaurants") or [])+(summary.get("more_restaurants") or [])
    hits=[row for row in rows if isinstance(row,dict) and row.get("rank")==index]
    if len(hits)!=1: raise ValueError("selected rank is absent or ambiguous")
    row=hits[0]
    if not _url(row.get("url")) or not row.get("name") or not row.get("provider") or row.get("link_status"):
        raise ValueError("selected restaurant source identity is unavailable")
    return row


def _identity(row):
    place=row.get("place") or {}
    # A shared directory ID alone cannot prove that two branch URLs are the
    # same restaurant. Keep the selected provider's branch URL independently.
    identity=[row.get("market"),row["provider"],str(place.get("id") or ""),row["url"]]
    return hashlib.sha256(json.dumps(identity,ensure_ascii=False).encode()).hexdigest()


_MENU_LINK_FIELDS=("menu_url","official_menu_url","menu_links","menu_files","menu_photos","menu_board_urls")
_MENU_DATA_FIELDS=(*_MENU_LINK_FIELDS,"menu_items","menu","menus","lunch_menu","drink_menu","dishes")
_NATIVE_FRESH_SECONDS=15*60


def _source_native_rows(data):
    if data.get("menu_hints_only") or data.get("menu_source") in ("popular_dishes","booking_upgrades"):
        return []
    values=data.get("menu_items") or full_menu_items(data)
    return [item for item in values if isinstance(item,dict)] if isinstance(values,list) else []


def _unconfirmed_native(rows,warnings):
    if rows:
        notice="prior native items and prices were not refreshed; treat them as unconfirmed"
        if notice not in warnings: warnings.append(notice)
    return [{**item,"menu_freshness":"unconfirmed"} for item in rows]


def _fresh_native(row, now):
    checked=row.get("menu_checked_at")
    return (type(checked) in (int,float) and math.isfinite(checked) and
            0<=now-checked<=_NATIVE_FRESH_SECONDS)


def _source_owner(data,row,*,official=False):
    # A card's menu_provider can describe partner native rows, not its own
    # unmapped image links. Only an explicit current official read or official
    # source marker changes the default image owner.
    official_source=(official or data.get("menu_source")=="official_menu" or
                     (data.get("menu_provider")=="official" and (data is not row or row["provider"]==MAP_SOURCE)))
    provider="official" if official_source else data.get("provider") or row["provider"]
    branch=(data.get("official_url") or row.get("official_url") or row["url"]) if provider=="official" else data.get("url") or row["url"]
    return provider,branch


def _menu_books(data, provider):
    """Keep source book-level wording once, separately from item facts."""
    records = []
    raw = data.get("menu_book_metadata")
    for book in (raw[:100] if isinstance(raw, list) else []):
        if not isinstance(book, dict) or book.get("source_provider") != provider or book.get("scope") != "menu_book":
            continue
        order = book.get("book_order")
        if type(order) is not int or not 1 <= order <= 10000:
            continue
        record = {"scope": "menu_book", "book_order": order, "source_provider": provider}
        for field, limit in (("title", 250), ("description", 4000), ("currency", 30), ("updated", 250)):
            value = book.get(field)
            if isinstance(value, str) and value.strip() and len(value) <= limit:
                record[field] = value
        records.append(record)
    return records


def _menu_sources(data,row,*,official=False):
    """List exact source records without expanding guest galleries or guessing provenance."""
    records={}
    source_map=data.get("menu_asset_sources")
    schedules=data.get("menu_asset_schedule")
    provider,branch=_source_owner(data,row,official=official)
    for key in _MENU_LINK_FIELDS:
        raw=data.get(key) or []
        if isinstance(raw,str): raw=[raw]
        if not isinstance(raw,list): continue
        for item in raw:
            value=_url(item.get("url") if isinstance(item,dict) else item)
            if not value: continue
            original=source_map.get(value) if isinstance(source_map,dict) else None
            if isinstance(original,dict):
                attr={field:original[field] for field in ("provider","branch_url","channel","menu_scope","menu_group","label")
                      if isinstance(original.get(field),str) and 0<len(original[field])<=2048}
            else:
                own_provider,own_branch=("official",data.get("official_url") or row.get("official_url") or row["url"]) if key=="official_menu_url" else (provider,branch)
                attr={"provider":own_provider,"branch_url":own_branch}
                if isinstance(data.get("menu_channel"),str): attr["channel"]=data["menu_channel"]
                if isinstance(data.get("menu_scope"),str): attr["menu_scope"]=data["menu_scope"]
            if isinstance(item,dict):
                for field in ("channel","menu_group"):
                    if isinstance(item.get(field),str): attr[field]=item[field]
                if isinstance(item.get("name"),str) and key=="menu_links": attr["label"]=item["name"]
            groups=schedule_groups(schedules.get(value) if isinstance(schedules,dict) and value in schedules else
                                   original.get("schedule_groups") if isinstance(original,dict) else None)
            if groups: attr["schedule_groups"]=groups
            checked=data.get("menu_current_checked_at") if value in (data.get("menu_current_assets") or []) else None
            if not checked and isinstance(original,dict): checked=original.get("current_checked_at")
            if isinstance(checked,str) and len(checked)<=80: attr["current_checked_at"]=checked
            direct=urlsplit(value).path.lower().endswith((".pdf",".png",".jpg",".jpeg",".webp",".tif",".tiff"))
            is_asset=key in ("menu_files","menu_photos","menu_board_urls") or direct
            if value in records:
                prior,was_asset=records[value]
                if prior.get("provider")=="official" and not isinstance(original,dict):
                    attr={**attr,**prior}
                else:
                    attr={**prior,**attr}
                is_asset=is_asset or was_asset
            records[value]=(attr,is_asset)
    # A native menu book is attributed to its own provider branch, never
    # a linked first-party or image source. 'updated' is the printed book
    # timestamp, not a claim of freshness or current availability.
    books = _menu_books(data, provider)
    if books and (native_url := _url(branch)):
        attr, is_asset = records.get(native_url, ({"provider": provider, "branch_url": branch}, False))
        if attr.get("provider") == provider and attr.get("branch_url") == branch:
            records[native_url] = ({**attr, "menu_books": books}, is_asset)
    return records


def _authoritative(data):
    return (data.get("menu_status")=="complete" and any(k in data for k in _MENU_DATA_FIELDS)
            and not any(data.get(k) for k in ("menu_assets_partial","_menu_failed","_enrich_failed","menu_hints_only","link_status")))


def collect(row,read_detail=None,read_official=None,*,now=None):
    """Keep authoritative replacement and incomplete refresh distinct within one source."""
    now=time.time() if now is None else now
    records=_menu_sources(row,row)
    native=_source_native_rows(row)
    warnings=[]
    source_complete=_authoritative(row)
    fresh_native=bool(native and source_complete and _fresh_native(row,now))
    official_checked=False
    official_row=dict(row)

    if read_detail and not fresh_native:
        try:
            detail=read_detail(row)
        except (OSError,ValueError,RuntimeError):
            detail=None
        if isinstance(detail,dict) and detail and not detail.get("link_status") and not detail.get("_enrich_failed"):
            official_checked=(detail.get("menu_provider")=="official" or detail.get("menu_source")=="official_menu" or
                              (row["provider"]==MAP_SOURCE and detail.get("_selected_menu_checked")))
            # Keep the selected provider branch; use newly observed official
            # links and missing branch address/ID fields from this verified
            # detail instead of only the earlier recommendation snapshot.
            for field in ("official_url","official_menu_url"):
                if value:=_url(detail.get(field)): official_row[field]=value
            place=dict(row.get("place") or {})
            for field in ("id","address"):
                if not (place.get(field) or row.get(field)) and detail.get(field):
                    place[field]=detail[field]
            official_row["place"]=place
            current=_source_native_rows(detail)
            incoming=_menu_sources(detail,official_row)
            provider,branch=_source_owner(detail,row)
            channel=detail.get("menu_channel")
            authoritative=_authoritative(detail)
            was_complete=source_complete
            source_complete=authoritative
            def same_source(attr):
                return (attr.get("provider"),attr.get("branch_url"))==(provider,branch) and (
                        not channel or attr.get("channel")==channel)
            # Complete inventory for one provider/branch/channel replaces only
            # that source. Other proven sources are not evidence of deletion.
            independent=False
            for url,(attr,is_asset) in list(records.items()):
                if url in incoming: continue
                if authoritative and same_source(attr):
                    del records[url]
                else:
                    independent=independent or (is_asset and not same_source(attr))
                    records[url]=({**attr,"freshness":"unconfirmed"},False)
            if current or authoritative:
                native=current
            else:
                native=_unconfirmed_native(native,warnings)
            if detail.get("_menu_failed"):
                native=_unconfirmed_native(native,warnings)
            # Fresh explicit attribution wins for every seen URL (old channel
            # or ownership metadata cannot seed cache identity). A failed
            # menu read may have carried old links forward; only an explicitly
            # checked asset from that attempt remains current evidence.
            if detail.get("_menu_failed"):
                checked=detail.get("menu_current_assets") or []
                incoming={url:(attr,is_asset) if url in checked else ({**attr,"freshness":"unconfirmed"},False)
                          for url,(attr,is_asset) in incoming.items()}
            records.update(incoming)
            if not authoritative and (was_complete or detail.get("menu_assets_partial") or detail.get("_menu_failed")):
                warnings.append("current provider exposes only partial or unavailable menu inventory")
            if authoritative and independent:
                source_complete=False
                warnings.append("independent menu sources retained; inventory not verified together")
        else:
            source_complete=False
            warnings.append("current provider detail unavailable; retained selected card source links")
            native=_unconfirmed_native(native,warnings)
            records={url:({**attr,"freshness":"unconfirmed"},False) for url,(attr,is_asset) in records.items()}
    elif native and source_complete and not fresh_native:
        source_complete=False
        warnings.append("selected card native menu freshness is unverified")
        native=_unconfirmed_native(native,warnings)
        records={url:({**attr,"freshness":"unconfirmed"},False) for url,(attr,is_asset) in records.items()}

    # A partial native menu and a menu photo are not proof that the first-
    # party menu has been covered. An explicit provider-listed official link
    # or homepage can supplement them; an authoritative complete native
    # menu still avoids redundant reads. Direct assets are read only once.
    official_link=_url(official_row.get("official_menu_url"))
    # A reviewed catalog mapping can accept an HTTP pointer while fetching
    # its registered HTTPS source. Generic site reads still require HTTPS.
    legacy_link=official_row.get("official_menu_url")
    mapped_pointer=(isinstance(legacy_link,str) and len(legacy_link)<=2048 and legacy_link.startswith("http://"))
    direct_asset=bool(official_link and urlsplit(official_link).path.lower().endswith(
                      (".pdf",".png",".jpg",".jpeg",".webp",".tif",".tiff")))
    if (read_official and not official_checked and not (native and source_complete) and
            (_url(official_row.get("official_url")) or official_link and not direct_asset or mapped_pointer)):
        try:
            detail=read_official(official_row)
            if isinstance(detail,dict) and detail:
                official_origin=(_url(detail.get("official_url")) or _url(official_row.get("official_url")) or
                                 _url(detail.get("official_menu_url")) or official_link)
                official_data={**detail,"menu_provider":"official","menu_source":"official_menu",
                               **({"official_url":official_origin} if official_origin else {})}
                extra_records=_menu_sources(official_data,official_row,official=True)
                extra_items=_source_native_rows(official_data)
                if source_complete and (extra_records or extra_items):
                    # A completed provider image inventory does not make
                    # independently found native HTML cover those images.
                    source_complete=False
                    warnings.append("independent official menu sources retained; inventory not verified together")
                records.update(extra_records)
                _,branch=_source_owner(official_data,official_row,official=True)
                for item in extra_items:
                    if source:=_url(item.get("source_url")):
                        records.setdefault(source,({"provider":"official","branch_url":branch},False))
                    if item not in native: native.append(item)
        except (OSError,ValueError,RuntimeError):
            warnings.append("official menu check unavailable")
    if len(native)>1000:
        warnings.append("native menu item limit reached")
        source_complete=False
    assets=[url for url,(_,is_asset) in records.items() if is_asset]
    if len(assets)>MAX_SOURCES:
        warnings.append("menu asset source limit reached")
        source_complete=False
    return native[:1000],list(records),assets[:MAX_SOURCES],warnings,source_complete,{url:attr for url,(attr,_) in records.items()}


def _request(raw):
    return MenuMuseRequest(raw["restaurant_id"],raw["source_provider"],raw["locale"],raw["extraction_version"],tuple(MenuAsset(**{**a,"page_sha256":tuple(a.get("page_sha256",()))}) for a in raw["assets"]))


def _state(run):
    root=Path(run)
    if not root.is_absolute() or root.is_symlink() or not root.is_dir() or not root.name.startswith("menu-muse-"):
        raise ValueError("invalid menu run")
    return root,_read(root/"request.json")


def _run_cache(cache,state):
    """A no-store (or old, unmarked) run cannot perform reusable cache I/O."""
    return cache if state.get("cache_policy")=="local" else MenuMuseCache(cache.directory,enabled=False)


def _cache_notice(state):
    return {"cache_policy":"source_no_store"} if state.get("cache_policy")=="source_no_store" else {}


def _coverage_notice(state):
    return {key:state[key] for key in ("unprepared_pages","source_limitations","native_document_status")
            if state.get(key)}


def _task(run,state,batch,*,cache):
    request=_request(state["request"])
    known=state.get("known_pages",[])
    known_refs={(x["asset_id"],x["page"]) for x in known}
    accepted={}
    for source in request.assets:
        accepted.setdefault(source.sha256,[]).append(source)
    assets=[]
    delivered=set(state.get("delivered_tiles",[]))
    for asset in batch.get("assets",[]):
        regions=[{"asset_id":source.asset_id,"page":e["page"],"region":e["region"]}
                 for e in asset["evidence"] for source in accepted.get(e["source_sha256"],[])
                 if type(e["page"]) is int and 1<=e["page"]<=source.page_count
                 and (source.asset_id,e["page"]) not in known_refs]
        if not regions: continue
        delivered.add(asset["content_sha256"])
        assets.append({"id":asset["content_sha256"],"path":asset["path"],"regions":regions})
    state["delivered_tiles"]=sorted(delivered)
    save(run/"request.json",state)
    token=batch.get("continuation")
    return {"status":"review_required","run":str(run),"restaurant":state["restaurant"],"request":request.to_dict(),
            "assets":assets,"continuation":json.dumps(token,separators=(",",":")) if token else None,
            "native_items":state["native_items"] if batch.get("batch_offset")==0 else [],"native_document_rows":state.get("native_document_rows",[]) if batch.get("batch_offset")==0 else [],
            "known_pages":[{"asset_id":x["asset_id"],"page":x["page"],"items":len(x["items"])} for x in known],"source_links":state["links"],"source_attribution":state.get("source_attribution",{}),"warnings":state["warnings"],
            "task":"Read only uncached visual regions. Preserve original name/price/notes; leave localized fields null. For starting/up-to prices keep the printed qualifier in price_display and leave amount_display null. Native PDF text is a review hint, not a confirmed row. Do not copy known pages. For unprepared pages with visible regions, report partial with unresolved reasons and each item's delivered tile_id and tile_order; do not claim an unavailable page inspected. After all batches submit original readings only. Never infer safety.",
            "response_schema":{"schema_version":1,"request":request.to_dict(),"status":"partial | complete","inspected_pages":[{"asset_id":"s1","page":1}],"unresolved":[],"items":[{"name_original":"printed text","name_translation":None,"category_original":None,"price_status":"amount | range | starting_price | up_to_price | market_price | included | not_shown | uncertain","amount_display":None,"currency_display":None,"price_display":None,"variant_original":None,"notes_original":[],"dietary":[],"sources":[{"asset_id":"s1","page":1}],"description_original":None,"description_translation":None,"price_qualifier_original":None,"availability_original":None,"channel_original":None,"category_order":None,"row_order":None,"source_locale":None}]},
            "complete":False,"menu_inventory_complete":False,"auto_publish":False,**_coverage_notice(state),**_cache_notice(state)}


def prepare(summary,index,lang,*,fetch,read_detail=None,read_official=None,cache=None,fetch_response=None):
    cache=cache or MenuMuseCache()
    path=Path(summary).resolve(); row=select(_read(path),index)
    native,links,urls,warnings,source_complete,attribution=collect(row,read_detail,read_official)
    # No paid inference or image reads for ordinary recommendation. Only this
    # explicit selection can materialize assets.
    if not urls or (native and source_complete):
        if native:
            return _native_response(path.parent,{**row,"menu_status":"complete" if source_complete else "partial"},lang,native,links,warnings,cache,attribution=attribution)
        return {"status":"link_only","restaurant":row["name"],"items":[],"source_links":links,"warnings":warnings,"complete":False,"auto_publish":False}
    run=create_owned_run(path.parent)
    with owned_run(run,"prepare") as owner:
        return _prepare_run(run,path.parent,row,lang,native,links,urls,warnings,source_complete,
                            attribution,fetch,fetch_response,cache,owner)


def _remove_raw(raw,fd,files,directory_identity):
    """Remove only source copies created by this invocation, never original paths."""
    try:
        if fd is None:
            info=raw.lstat()
            if (info.st_dev,info.st_ino)!=directory_identity or not stat.S_ISDIR(info.st_mode):
                raise ValueError("generated menu source directory changed")
        for name,identity in files.items():
            try:
                info=(os.stat(name,dir_fd=fd,follow_symlinks=False) if fd is not None else (raw/name).lstat())
            except FileNotFoundError: continue
            if (not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or
                    (info.st_dev,info.st_ino)!=identity):
                raise ValueError("generated menu source changed")
            if fd is not None:os.unlink(name,dir_fd=fd)
            else:(raw/name).unlink()
        info=raw.lstat()
        if (info.st_dev,info.st_ino)!=directory_identity or not stat.S_ISDIR(info.st_mode):
            raise ValueError("generated menu source directory changed")
        try:raw.rmdir()
        except OSError:
            # Unknown entries are never recursive deletion targets.
            pass
    finally:
        if fd is not None:os.close(fd)


def _prepare_run(run,parent,row,lang,native,links,urls,warnings,source_complete,attribution,
                 fetch,fetch_response,cache,owner):
    raw=run/"source"; raw.mkdir(mode=0o700)
    info=raw.lstat();directory_identity=(info.st_dev,info.st_ino)
    fd=None
    if (hasattr(os,"O_DIRECTORY") and hasattr(os,"O_NOFOLLOW") and os.open in os.supports_dir_fd
            and os.stat in os.supports_dir_fd and os.unlink in os.supports_dir_fd):
        fd=os.open(raw,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        opened=os.fstat(fd)
        if (opened.st_dev,opened.st_ino)!=directory_identity:
            os.close(fd);raise ValueError("generated menu source directory changed")
    sources=[]; aggregate=0; raw_files={}; batch=None
    try:
        refresh=MenuImageRefresh(cache,_identity(row),row["provider"],lang,CONTRACT,attribution,fetch_response)
        def acquire(n,url,*,force=False):
            nonlocal aggregate
            try:
                data=refresh.read(url,row,f"s{n}",fetch,force=force)
                if data is None and f"s{n}" in refresh.reused: return
                if not isinstance(data,bytes) or not 0<len(data)<=MAX_BYTES or aggregate+len(data)>64*1024*1024:
                    raise ValueError("menu asset bounds")
                aggregate+=len(data)
                suffix=(".pdf" if data.startswith(b"%PDF-") else ".png" if data.startswith(b"\x89PNG\r\n\x1a\n") else ".jpg" if data.startswith(b"\xff\xd8\xff") else ".webp" if data.startswith(b"RIFF") and data[8:12]==b"WEBP" else ".tiff" if data.startswith((b"II*\x00",b"MM\x00*")) else None)
                if not suffix: raise ValueError("unsupported menu asset signature")
                name=f"source-{n:03d}{suffix}"
                flags=os.O_WRONLY|os.O_CREAT|os.O_EXCL|getattr(os,"O_NOFOLLOW",0)
                handle=(os.open(name,flags,0o600,dir_fd=fd) if fd is not None else os.open(raw/name,flags,0o600))
                with os.fdopen(handle,"wb") as f:
                    info=os.fstat(f.fileno());raw_files[name]=(info.st_dev,info.st_ino)
                    f.write(data)
                sources.append({"path":str(raw/name),"source_url":url,"source_id":f"s{n}"})
            except (ValueError,OSError,RuntimeError): warnings.append(f"menu source unavailable: {url}")
        for n,url in enumerate(urls,1):
            acquire(n,url)
        # An earlier conditional response from the same source scope must
        # not stand in for a representation now marked no-store.
        if refresh.no_store_scopes:
            for source_id,entry in list(refresh.reused.items()):
                if entry.asset.scope_sha256 in refresh.no_store_scopes:
                    acquire(int(source_id[1:]),entry.asset.source_url,force=True)
            sources.sort(key=lambda source:int(source["source_id"][1:]))
        if sources or refresh.reused:
            batch=prepare_menu_muse_assets(sources,run/"assets",allow_empty=bool(refresh.reused))
    finally:
        _remove_raw(raw,fd,raw_files,directory_identity)
    cache_policy="source_no_store" if refresh.no_store_scopes else "local"
    cache=_run_cache(cache,{"cache_policy":cache_policy})
    if batch is None:
        return _native_fallback(parent,row,lang,native,links,warnings,cache,attribution,cache_policy=cache_policy)
    request_assets=[]; doc_rows=[]; unprepared_pages=[]; source_limitations=[]
    for group in batch["source_groups"]:
        pages=group.get("page_count")
        if not isinstance(pages,int) or not 1<=pages<=30:
            warnings.append("unprepared source page count"); continue
        hashes={x["page"]:x["sha256"] for x in batch.get("page_hashes",{}).get(group["content_sha256"],[])}
        page_hashes=tuple(hashes[n] for n in range(1,pages+1)) if len(hashes)==pages else ()
        seen_scopes=set()
        for ref in group["sources"]:
            scope=refresh.scope_key(ref["source_url"])
            if scope in seen_scopes: continue
            seen_scopes.add(scope)
            asset=MenuAsset(ref["source_id"],ref["source_url"],group["content_sha256"],pages,page_hashes,scope)
            request_assets.append(asset)
            for item in (group.get("native_text") or {}).get("items",[]):
                doc_rows.append({"asset_id":ref["source_id"],**{k:item.get(k) for k in ("page","name_original","category_original","amount_display","currency_display","price_display","variant_original","notes_original","price_status","price_qualifier_original","bound_amount_display")},
                                 "raw_text":_text(item.get("raw_text"))})
        refresh.observe(group,asset,sources)
        if group.get("limitations") or group.get("unprepared_pages"):
            warnings.append("source has unprepared pages or visual limitations")
    bounded=[]
    for asset in refresh.merge_assets(request_assets):
        if sum(a.page_count for a in bounded)+asset.page_count>30:
            warnings.append("source page bound reached"); continue
        bounded.append(asset)
    request_assets=bounded
    accepted_ids={a.asset_id for a in request_assets}
    doc_rows=[item for item in doc_rows if item["asset_id"] in accepted_ids]
    # Associate coverage with the actual accepted identity, including when a
    # prior conditional alias wins over an identical freshly prepared source.
    groups_by_hash={group["content_sha256"]:group for group in batch["source_groups"]}
    for asset in request_assets:
        if (group:=groups_by_hash.get(asset.sha256)) is None: continue
        hashes={entry["page"] for entry in batch.get("page_hashes",{}).get(asset.sha256,[])}
        unprepared_pages.extend({"asset_id":asset.asset_id,"page":page} for page in range(1,asset.page_count+1)
                                if page not in hashes)
        if group.get("limitations"):
            source_limitations.append({"asset_id":asset.asset_id,"source_url":asset.source_url,"reasons":group["limitations"]})
    coverage={"unprepared_pages":unprepared_pages,"source_limitations":source_limitations}
    if doc_rows:
        coverage["native_document_status"]="review_hints_only"
    if not request_assets:
        # No completed review exists; preserve the protected generated run.
        return _native_fallback(parent,row,lang,native,links,warnings,cache,attribution,cache_policy=cache_policy)
    request=MenuMuseRequest(_identity(row),row["provider"],lang,CONTRACT,tuple(request_assets))
    state={"request":request.to_dict(),"restaurant":row["name"],"links":links,"warnings":warnings,"native_items":native,"native_document_rows":doc_rows,"source_attribution":attribution,"inventory_complete":source_complete,"known_pages":[],"delivered_tiles":[],"source_locale":canonical_locale(row.get("menu_source_locale")),"cache_policy":cache_policy,**coverage}
    if cache._on() and not warnings and (prior:=cache.get(request)) is not None and prior.complete:
        save(run/"request.json",state)
        if owner:
            owner.capture_assets()
            owner.review(source_complete,no_visual=True)
        return _localized(run,state,prior.to_dict(),cache,status="cache_hit",owner=owner)
    for asset in request.assets:
        if not asset.page_sha256: continue
        revalidated=refresh.known_pages(asset)
        if revalidated:
            state["known_pages"].extend(revalidated)
            continue
        for page in range(1,asset.page_count+1) if cache._on() else ():
            if (prior:=cache.get_page(request,asset.asset_id,page)) is not None:
                state["known_pages"].append({"asset_id":asset.asset_id,"page":page,"items":prior["items"]})
    save(run/"request.json",state)
    if owner:owner.capture_assets()
    # No visual review can be submitted if no accepted region was prepared.
    # PDF text candidates remain explicitly unconfirmed.
    manifest=_read_asset_manifest(run/"assets"/"manifest.json") if unprepared_pages else None
    visible_hashes={(e["source_sha256"],e["page"]) for item in manifest["assets"] for e in item["evidence"]} if manifest else set()
    has_visual=any((asset.sha256,page) in visible_hashes for asset in request.assets
                   for page in range(1,asset.page_count+1)) if manifest else bool(batch["total_assets"])
    if not has_visual and not state["known_pages"]:
        if doc_rows:
            coverage["native_document_status"]="review_unavailable"
            state["native_document_status"]="review_unavailable"
            save(run/"request.json",state)
        return _native_fallback(parent,row,lang,native,links,warnings,cache,attribution,
                                cache_policy=cache_policy,coverage=coverage)
    if len(state["known_pages"])==sum(a.page_count for a in request.assets):
        if owner:owner.delivery(None)
        payload={"schema_version":1,"request":request.to_dict(),"status":"complete","inspected_pages":[],"unresolved":[],"items":[]}
        return _finish_locked(run,payload,cache=cache,owner=owner)
    # If every available region was already recognized and remaining pages have
    # no visual assets, return the known subset rather than an empty host task.
    if manifest is not None and state["known_pages"]:
        known_refs={(entry["asset_id"],entry["page"]) for entry in state["known_pages"]}
        if not any((asset.sha256,page) in visible_hashes and (asset.asset_id,page) not in known_refs
                   for asset in request.assets for page in range(1,asset.page_count+1)):
            if owner:owner.delivery(None)
            payload={"schema_version":1,"request":request.to_dict(),"status":"partial","inspected_pages":[],
                     "unresolved":["unprepared source pages"],"items":[]}
            return _finish_locked(run,payload,cache=cache,owner=owner)
    return _next_useful_batch(run,state,batch,cache,owner=owner)


def continuation(run,token,*,cache=None):
    with owned_run(run,"continue") as owner:
        root,state=_state(run)
        batch=continue_menu_muse_assets(root/"assets",parse_menu_json(token))
        return _next_useful_batch(root,state,batch,_run_cache(cache or MenuMuseCache(),state),owner=owner)


def _next_useful_batch(run,state,batch,cache,*,owner=None):
    task=_task(run,state,batch,cache=cache)
    while not task["assets"] and task["continuation"]:
        batch=continue_menu_muse_assets(run/"assets",parse_menu_json(task["continuation"]))
        task=_task(run,state,batch,cache=cache)
    if owner:owner.delivery(task["continuation"])
    return task


def _read_asset_manifest(path):
    path=Path(path)
    if path.is_symlink() or not path.is_file() or path.stat().st_size>12_000_000:
        raise ValueError("invalid asset manifest")
    manifest=parse_menu_json(path.read_bytes(),limit=12_000_000)
    if type(manifest) is not dict: raise ValueError("invalid asset manifest")
    claimed=manifest.pop("run_id",None)
    actual=hashlib.sha256(json.dumps(manifest,ensure_ascii=False,separators=(",",":"),allow_nan=False).encode()).hexdigest()
    if claimed!=actual: raise ValueError("asset manifest changed")
    return manifest


def _text_id(entry, target_locale):
    identity={**entry,"text":exact_text(entry["text"]),"target_locale":canonical_locale(target_locale),
              "policy":TRANSLATION_POLICY}
    return hashlib.sha256(json.dumps(identity,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()).hexdigest()[:32]


def _text(value):
    if not isinstance(value,str) or not value.strip() or len(value)>1000:
        return None
    if any((ord(c)<32 and c not in "\n\t") or 0xD800<=ord(c)<=0xDFFF for c in value):
        return None
    return value


def _translation_base_context(item, request, attribution, assets):
    # Stable provenance is shared by all actual text slots in this row.
    # Never use image content digests, current prices or guessed equivalence.
    referenced=[assets[ref["asset_id"]] for ref in item.get("sources",[]) if isinstance(ref,dict) and ref.get("asset_id") in assets]
    scopes={asset.scope_sha256 for asset in referenced if asset.scope_sha256}
    metadata=[attr for asset in referenced if isinstance(attr:=attribution.get(asset.source_url),dict)]
    if not referenced and _text(url:=item.get("source_url")):
        # Native menu pages without asset references still have an exact
        # source boundary. No URL or potentially sensitive query text goes
        # into a translation entry; the scope digest is enough. A verified
        # attribution cannot collapse separate native menu URLs.
        scopes.add(source_scope(url,{}))
        attr=attribution.get(url)
        if isinstance(attr,dict):
            metadata.append(attr)
            scopes.add(source_scope(url,attr))

    def single(key):
        choices={entry[key] for entry in metadata if _text(entry.get(key))}
        return next(iter(choices)) if len(choices)==1 else None

    provider=item.get("source_provider") or single("provider") or request.source_provider
    scope=(next(iter(scopes)) if len(scopes)==1 else hashlib.sha256(json.dumps(sorted(scopes)).encode()).hexdigest()) if scopes else None
    groups={json.dumps(group,ensure_ascii=False,sort_keys=True):group
            for attr in metadata for group in schedule_groups(attr.get("schedule_groups"))}
    schedule=json.dumps([groups[key] for key in sorted(groups)],ensure_ascii=False,separators=(",",":")) if groups else None
    book_order=item.get("menu_book_order")
    values={"provider":provider,"source_scope":scope,"source_kind":item.get("source"),
            "channel":item.get("channel_original") or single("channel") or item.get("menu_group"),
            "menu_scope":item.get("menu_scope") or single("menu_scope"),"menu":item.get("menu") or single("label"),
            "service":item.get("meal"),"schedule":schedule,
            "menu_group":item.get("menu_group"),
            "menu_book_order":str(book_order) if type(book_order) is int and 1<=book_order<=10000 else None,
            "variant_group":item.get("variant_group")}
    return {key:exact_text(value) for key,value in values.items() if _text(value)}


def _field_context(item, field, base):
    # Copy the normalized base; every slot owns an independent context.
    values=dict(base)
    if field!="category_original" and _text(section:=item.get("category_original")):
        values["section"]=exact_text(section)
    if field=="name_original" and _text(description:=item.get("description_original")):
        values["description"]=exact_text(description)
    elif field not in ("name_original","category_original","channel_original") and _text(name:=item.get("name_original")):
        values["name"]=exact_text(name)
    return values


def _translation_context(item, field, request, attribution):
    return _field_context(item,field,_translation_base_context(
        item,request,attribution,{asset.asset_id:asset for asset in request.assets}))


def _translation_slots(items,request,source,attribution):
    """Yield one independently cacheable original field or note, not entire rows."""
    assets={asset.asset_id:asset for asset in request.assets}
    for item in items:
        # Null/empty explicitly means unknown; only an absent field inherits
        # the caller's attested source locale.
        locale=canonical_locale(item.get("source_locale",source))
        base=None

        def context(field):
            nonlocal base
            if base is None:
                base=_translation_base_context(item,request,attribution,assets)
            return _field_context(item,field,base)

        for field,translation in zip(TRANSLATABLE_FIELDS,TRANSLATION_FIELDS):
            value=item.get(field)
            if field=="notes_original":
                if not isinstance(value,list) or not value: continue
                if not isinstance(item.get(translation),list) or len(item[translation])!=len(value):
                    item[translation]=[None]*len(value)
                for index,note in enumerate(value):
                    if _text(note):
                        yield item,translation,index,{"field":field,"text":exact_text(note),"source_locale":locale,"context":context(field)}
            elif _text(value):
                yield item,translation,None,{"field":field,"text":exact_text(value),"source_locale":locale,"context":context(field)}
        if _text(note:=item.get("section_note")):
            sense=context("category_original")
            if _text(section:=item.get("category_original")): sense["section"]=exact_text(section)
            yield item,"section_note_translation",None,{"field":"notes_original","text":exact_text(note),"source_locale":locale,"context":sense}
        yield from _option_slots(item,locale,context)


def _option_slots(item,locale,context_for):
    """Localize native options separately, retaining every original and price."""
    base=None
    for collection in ("options","choices","variations"):
        options=item.get(collection)
        if not isinstance(options,list) or not options: continue
        if base is None: base=context_for("variant_original")
        translated=collection+"_translation"
        # Old nested entries could have been written under an inherited
        # parent locale even when an explicit option locale differed. Expire
        # only that option-specific key family, leaving top-level v5 warm.
        collection_context={**base,"option_collection":collection,"option_locale_policy":"nested-evidence-v2"}
        if not isinstance(item.get(translated),list) or len(item[translated])!=len(options):
            item[translated]=[None]*len(options)
        for index,option in enumerate(options):
            if _text(option):
                yield item,translated,index,{"field":"variant_original","text":exact_text(option),"source_locale":locale,"context":collection_context}
            if not isinstance(option,dict): continue
            if not isinstance(item[translated][index],dict): item[translated][index]={}
            localized=item[translated][index]
            option_locale=canonical_locale(option.get("source_locale",locale))
            context={**collection_context,**({"option_group":exact_text(option["group"])} if _text(option.get("group")) else {})}
            for key,field in (("name","variant_original"),("description","description_original"),("group","category_original"),
                              ("price_qualifier","price_qualifier_original")):
                value=(_text(option.get("price_qualifier_original")) or option.get(key)
                       if key=="price_qualifier" else option.get(key))
                if not _text(value): continue
                sense={**context,**({"option":exact_text(option["name"])} if key in ("description","price_qualifier") and _text(option.get("name")) else {}),
                       **({"option_description":exact_text(option["description"])} if key in ("name","price_qualifier") and _text(option.get("description")) else {})}
                yield localized,key,None,{"field":field,"text":exact_text(value),"source_locale":option_locale,"context":sense}


def _slot_value(item,field,index):
    return item.get(field) if index is None else item[field][index]


def _set_slot(item,field,index,value):
    if index is None: item[field]=value
    else: item[field][index]=value


def _cache_text(cache,request,entry,value=None):
    if not cache._on():
        return value
    field,text,source=entry["field"],entry["text"],entry["source_locale"]
    note=field=="notes_original"
    original={field:[text] if note else text}
    args=(request,original,source,request.locale,TRANSLATION_POLICY)
    if value is not None:
        cache.put_translation(*args,{field:[value] if note else value},context=entry["context"])
        return value
    result=cache.get_translation(*args,context=entry["context"])
    return (result[field][0] if note else result[field]) if result is not None else None


def _keyed_translation_slots(items,request,source,attribution):
    """Resolve immutable originals and their exact run-local identity once."""
    target=canonical_locale(request.locale)
    for item,field,index,entry in _translation_slots(items,request,source,attribution):
        yield item,field,index,entry,_text_id(entry,target)


def _translate_items(items,request,source,cache,*,attribution=None,
                     typed_source=False,native_ids=(),unresolved=(),prepared_slots=None):
    pending={}
    memo={}
    food_memo={}
    unresolved=set(unresolved)
    native_ids=set(native_ids)
    chars=0
    size=0
    target=canonical_locale(request.locale)
    defer_l1=cache._on()
    slots=(_keyed_translation_slots(items,request,source,attribution or {})
           if prepared_slots is None else prepared_slots)
    for item,field,index,entry,key in slots:
        text,locale=entry["text"],entry["source_locale"]
        trusted=typed_source or id(item) in native_ids
        supplied=_text(_slot_value(item,field,index)) if trusted else None
        # Official/current-run values outrank any cache hit. Memoization only
        # reuses deterministic decisions or a cache lookup for the exact key.
        if trusted and supplied:
            chosen=supplied
        elif key in unresolved:
            chosen=None
        elif key in memo:
            chosen=memo[key]
        else:
            if locale_matches(locale,target):
                chosen=text
            else:
                # A field that cannot enter this already nonempty batch
                # need not repeatedly probe Food/L1 on every continuation.
                # Leave it unresolved in the private working result; the
                # next pass checks it fresh when it fits. No negative cache
                # or cross-pass decision is persisted. An all-warm menu
                # still performs its usual one exact lookup per key.
                # Disabled/no-store cache paths need no deferral preflight.
                entry_bytes=None
                deferred=False
                if defer_l1 and pending:
                    deferred=(len(pending)>=MAX_TRANSLATION_FIELDS or
                              chars+len(text)>MAX_TRANSLATION_CHARS)
                    if not deferred:
                        entry_bytes=len(json.dumps({key:entry},ensure_ascii=False,separators=(",",":")).encode("utf-8"))+1
                        deferred=size+entry_bytes>MAX_TRANSLATION_BYTES
                if deferred:
                    chosen=None
                else:
                    known=None
                    if entry["field"]=="name_original":
                        label_key=(text,locale,target)
                        if label_key not in food_memo:
                            food_memo[label_key]=exact_food_label(text,locale,target)
                        known=food_memo[label_key]
                    chosen=known if known is not None else _cache_text(cache,request,entry)
                    if (chosen is None and len(pending)<MAX_TRANSLATION_FIELDS
                            and chars+len(text)<=MAX_TRANSLATION_CHARS):
                        if entry_bytes is None:
                            entry_bytes=len(json.dumps({key:entry},ensure_ascii=False,separators=(",",":")).encode("utf-8"))+1
                        if size+entry_bytes<=MAX_TRANSLATION_BYTES:
                            pending[key]=entry
                            chars+=len(text)
                            size+=entry_bytes
            memo[key]=chosen
        _set_slot(item,field,index,chosen)
    return pending


_NATIVE_ORIGINALS={"name_original":("name",),"description_original":("desc_original","description","desc"),
                   "category_original":("section_original","section","category"),"variant_original":("variant",),
                   "price_qualifier_original":("price_qualifier",),"availability_original":("availability",),
                   "channel_original":("channel",),"notes_original":("notes",)}
_NATIVE_LOCALIZED={"name_translation":("name",),"description_translation":("description","desc"),
                   "category_translation":("section","category"),"variant_translation":("variant",)}


def _native_item(item,target):
    value=dict(item)
    for collection in ("options","choices","variations"):
        value.pop(collection+"_translation",None)
    official=locale_matches(item.get("translation_locale"),target)
    source_is_target=locale_matches(item.get("source_locale"),target)
    declared_fields=item.get("translation_fields")

    def official_value(field,original,candidate):
        declared="translation_fields" not in item or isinstance(declared_fields,list) and field in declared_fields
        return (candidate if official and declared and _text(original) and _text(candidate)
                and (exact_text(candidate.strip())!=exact_text(original.strip()) or source_is_target) else None)

    note=official_value("section_note_translation",value.get("section_note"),value.get("section_note_translation"))
    if note is None: value.pop("section_note_translation",None)
    else: value["section_note_translation"]=note
    for original,translated in zip(TRANSLATABLE_FIELDS,TRANSLATION_FIELDS):
        original_names=_NATIVE_ORIGINALS[original]
        source=value.get(original)
        # Existing normalized providers distinguish original from localized
        # text by paired fields. Preserve both, without treating a provider's
        # requested locale (or a market default) as explicit language evidence.
        explicit=source or (value.get(original_names[0]) if original_names[0].endswith("_original") else None)
        if original=="notes_original":
            raw_notes=source if isinstance(source,list) else value.get("notes") or []
            value[original]=[note for note in raw_notes if _text(note)] if isinstance(raw_notes,list) else []
            provided=item.get(translated)
            value[translated]=[official_value(translated,original_note,translated_note)
                               for original_note,translated_note in zip(value[original],provided)] if (
                                   isinstance(provided,list) and len(provided)==len(value[original])) else None
            continue
        value[original]=_text(source) or next((_text(value.get(name)) for name in original_names if _text(value.get(name))),None)
        candidate=_text(item.get(translated))
        if not candidate and explicit:
            candidate=next((_text(item.get(name)) for name in _NATIVE_LOCALIZED.get(translated,()) if _text(item.get(name))),None)
        # A provider fallback that simply repeats another language is not a
        # localized source field. Identity in the same language needs no cache.
        paired=_text(explicit) or canonical_locale(item.get("source_locale"))!="und"
        value[translated]=official_value(translated,value[original],candidate) if paired else None
    return value


def _native_rows(items,locale,warnings):
    rows=[value for item in items if isinstance(item,dict) if (value:=_native_item(item,locale)).get("name_original")]
    if len(rows)!=len(items) and "some native menu rows could not be interpreted" not in warnings:
        warnings.append("some native menu rows could not be interpreted")
    return rows


def _native_fallback(parent,row,locale,items,links,warnings,cache,attribution,*,cache_policy="local",coverage=None):
    if items:
        return _native_response(parent,{**row,"menu_status":"partial"},locale,items,links,warnings,cache,
                                attribution=attribution,final_status="native_partial",cache_policy=cache_policy,coverage=coverage)
    return {"status":"link_only","restaurant":row["name"],"items":[],"source_links":links,
            "source_attribution":attribution,"warnings":warnings,"complete":False,"auto_publish":False,
            **_coverage_notice(coverage or {}),**_cache_notice({"cache_policy":cache_policy})}


def _native_response(parent,row,locale,items,links,warnings,cache,*,attribution=None,final_status="native",cache_policy="local",coverage=None):
    # Native source rows never need image model reading. Their textual fields
    # share the same translation key contract as visually read menu rows.
    root=create_owned_run(parent)
    with owned_run(root,"prepare") as owner:
        request=MenuMuseRequest(_identity(row),row["provider"],locale,CONTRACT,
            (MenuAsset("native",row["url"],hashlib.sha256(json.dumps(items,ensure_ascii=False,sort_keys=True).encode()).hexdigest(),1),))
        rows=_native_rows(items,locale,warnings)
        state={"native_mode":True,"request":request.to_dict(),"restaurant":row["name"],
               "source_locale":canonical_locale(row.get("menu_source_locale")),"links":links,"warnings":warnings,
               "source_attribution":attribution or {},"final_status":final_status,"cache_policy":cache_policy,
               "complete":row.get("menu_status")=="complete" and not warnings,**(coverage or {})}
        save(root/"request.json",state)
        if owner:owner.review(state["complete"],no_visual=True)
        return _native_localized(root,state,rows,cache,typed_source=True,owner=owner)


def _native_localized(root,state,items,cache,*,typed_source=False,owner=None,prepared_slots=None,persist=True):
    request=_request(state["request"])
    cache=_run_cache(cache,state)
    unresolved=state.get("translation_unresolved",[])
    pending=_translate_items(items,request,state["source_locale"],cache,typed_source=typed_source,
                             attribution=state.get("source_attribution"),unresolved=unresolved,
                             prepared_slots=prepared_slots)
    if persist:
        save(root/"result.json",{"items":items})
        save(root/"translation-pending.json",pending)
        if owner:owner.localization(pending,complete=state["complete"],unresolved=unresolved)
    return {"status":"translation_required" if pending else state.get("final_status","native"), "run":str(root),"restaurant":state["restaurant"],
            "items":[] if pending else items,"translation_pending":pending,"translation_unresolved":unresolved,
            "localization_complete":not pending and not unresolved,"target_locale":request.locale,
            "source_links":state["links"],"source_attribution":state.get("source_attribution",{}),"warnings":state["warnings"],"complete":state["complete"],"auto_publish":False,**_coverage_notice(state),**_cache_notice(state)}


def _localized(run,state,payload,cache,*,status="validated",current_translations=False,native_items=None,owner=None,prepared_slots=None,persist=True):
    request=_request(state["request"])
    cache=_run_cache(cache,state)
    if native_items is None:
        before=len(state["warnings"])
        native_items=_native_rows(state["native_items"],request.locale,state["warnings"])
        if persist and len(state["warnings"])!=before:
            save(run/"request.json",state)
    unresolved=state.get("translation_unresolved",[])
    # Keep native and visual evidence in separate result collections while
    # sharing exactly one bounded localization pass and continuation.
    pending=_translate_items([*payload["items"],*native_items],request,state["source_locale"],cache,
                             attribution=state.get("source_attribution"),
                             typed_source=current_translations,native_ids={id(item) for item in native_items},unresolved=unresolved,
                             prepared_slots=prepared_slots)
    valid=validate_muse_menu(request,payload)
    result=valid.to_dict()
    if persist:
        save(run/"result.json",{**result,**({"native_items":native_items} if native_items else {})})
        save(run/"translation-pending.json",pending)
        # Keep recognition independent of locale and policy; do not duplicate
        # target text in the recognition cache or merge native rows into it.
        if cache._on() and status!="cache_hit" and not current_translations:
            recognized={**result,"items":[recognition_item(item) for item in result["items"]]}
            cache.put(request,recognized)
        if owner:owner.localization(pending,complete=bool(valid.complete and state.get("inventory_complete")
                                         and not state["warnings"]),unresolved=unresolved)
    return {"status":"translation_required" if pending else status,"run":str(run),"result":result if not pending else None,
            "translation_pending":pending,"translation_unresolved":unresolved,"localization_complete":not pending and not unresolved,
            "target_locale":request.locale,"restaurant":state["restaurant"],"native_items":[] if pending else native_items,
            "source_links":state["links"],"source_attribution":state.get("source_attribution",{}),"warnings":state["warnings"],
            "complete":valid.complete,"menu_inventory_complete":bool(state.get("inventory_complete") and valid.complete and not state["warnings"]),
            "coverage_scope":"prepared_sources_only","auto_publish":False,**_coverage_notice(state),**_cache_notice(state)}


def _review_fragment(request,payload,known_pages):
    """Validate raw fragment shape and the consolidated result before indexing refs."""
    fields={"schema_version","request","status","inspected_pages","unresolved","items"}
    if type(payload) is not dict or set(payload)!=fields:
        raise ValueError("invalid menu result fields")
    if payload["request"]!=request.to_dict():
        raise ValueError("response request/source hash mismatch")
    if type(payload["items"]) is not list or type(payload["inspected_pages"]) is not list:
        raise ValueError("invalid menu result lists")
    merged={**payload,"items":[*payload["items"],*(item for page in known_pages for item in page["items"])],
            "inspected_pages":[*payload["inspected_pages"],*({"asset_id":page["asset_id"],"page":page["page"]} for page in known_pages)]}
    reviewed=validate_muse_menu(request,merged)
    values=reviewed.to_dict()
    values["items"].sort(key=lambda item:(item["sources"][0]["asset_id"],item["sources"][0]["page"],
                                         item.get("category_order") or 9999,item.get("row_order") or 9999))
    return validate_muse_menu(request,values)


def finish(run,payload,*,cache=None):
    with owned_run(run,"finish") as owner:
        return _finish_locked(run,payload,cache=cache,owner=owner)


def _finish_locked(run,payload,*,cache=None,owner=None):
    root,state=_state(run); request=_request(state["request"]); cache=_run_cache(cache or MenuMuseCache(),state)
    reviewed=_review_fragment(request,payload,state["known_pages"])
    source_partial=bool(state["warnings"])
    known={(x["asset_id"],x["page"]) for x in state["known_pages"]}
    inspected={(x["asset_id"],x["page"]) for x in payload.get("inspected_pages",[])}
    if known & inspected: raise ValueError("known pages are merged locally; do not repeat them")
    manifest=_read_asset_manifest(root/"assets"/"manifest.json")
    original_ids={}
    for entry in request.assets:
        original_ids.setdefault(entry.sha256,[]).append(entry)
    required_tiles={}
    tile_orders={}
    prepared_hashes={source_hash:{entry["page"] for entry in pages}
                     for source_hash,pages in manifest["page_hashes"].items()}
    incomplete={(asset.asset_id,page) for asset in request.assets if asset.sha256 in prepared_hashes
                for page in range(1,asset.page_count+1) if page not in prepared_hashes[asset.sha256]
                and (asset.asset_id,page) not in known}
    if incomplete and reviewed.complete:
        raise ValueError("unprepared source pages require partial status and unresolved reasons")
    for asset in manifest["assets"]:
        for evidence in asset["evidence"]:
            for entry in original_ids.get(evidence["source_sha256"],[]):
                if not 1<=evidence["page"]<=entry.page_count: continue
                ref=(entry.asset_id,evidence["page"])
                required_tiles.setdefault(ref,set()).add(asset["content_sha256"])
                region=evidence["region"]
                tile_orders.setdefault((ref,asset["content_sha256"]),set()).add(
                    (region["row"]-1)*region["columns"]+region["column"])
    delivered=set(state.get("delivered_tiles",[]))
    for ref in inspected:
        if ref not in required_tiles or not required_tiles[ref]<=delivered:
            raise ValueError("source page has missing or undelivered visual regions")
    for item in payload.get("items",[]):
        for ref in item.get("sources",[]):
            key=(ref["asset_id"],ref["page"])
            if key not in inspected or (ref.get("tile_id") and ref["tile_id"] not in required_tiles.get(key,set())):
                raise ValueError("new item must reference a delivered source page/tile")
            if key in incomplete and ref.get("tile_order") not in tile_orders.get((key,ref.get("tile_id")),set()):
                raise ValueError("item on an unprepared source page needs a delivered tile reference")
    if incomplete:
        refs=[{"asset_id":asset_id,"page":page} for asset_id,page in sorted(incomplete)]
        if state.get("unprepared_pages")!=refs:
            state["unprepared_pages"]=refs
            save(root/"request.json",state)
    # A fully reviewed prepared subset can be reused even when the upstream
    # inventory itself is partial. Do not upgrade that subset to a full menu.
    result=reviewed
    if source_partial and reviewed.complete:
        result=validate_muse_menu(request,{**reviewed.to_dict(),"status":"partial","unresolved":[*state["warnings"]]})
    if reviewed.complete and cache._on():
        values=reviewed.to_dict()
        for asset in request.assets:
            if not asset.page_sha256: continue
            for page in range(1,asset.page_count+1):
                if (asset.asset_id,page) in known: continue
                items=[{**item,"sources":[s for s in item["sources"] if (s["asset_id"],s["page"])==(asset.asset_id,page)]} for item in values["items"] if any((s["asset_id"],s["page"])==(asset.asset_id,page) for s in item["sources"])]
                if items:
                    cache.put_page(request,asset.asset_id,page,{"schema_version":1,"request":request.to_dict(),"status":"complete","inspected_pages":[{"asset_id":asset.asset_id,"page":page}],"unresolved":[],"items":items})
    if owner:owner.review(bool(result.complete and state.get("inventory_complete") and not state["warnings"]))
    return _localized(root,state,result.to_dict(),cache,owner=owner)


def _translation_answers(payload,pending):
    """Validate an entire response before any cache write; None is unresolved."""
    if type(payload) is not dict or set(payload)!=set(pending):
        raise ValueError("translations must match all pending text ids")
    answers={}
    for key,entry in pending.items():
        value=payload[key]
        if value is None:
            answers[key]=None
        elif type(value) is dict:
            if set(value)!={"text","status"} or value["status"]!="preserved" or not _text(value["text"]) or exact_text(value["text"])!=entry["text"]:
                raise ValueError("preserved translation must explicitly retain the original text")
            answers[key]=entry["text"]
        elif _text(value):
            # A bare source echo is not confirmation that it is target-readable.
            answers[key]=value if exact_text(value.strip())!=exact_text(entry["text"].strip()) else None
        else:
            raise ValueError("invalid translated menu text")
    return answers


def finish_translations(run,payload,*,cache=None):
    with owned_run(run,"translate_validate") as owner:
        return _finish_translations_locked(run,payload,cache=cache,owner=owner)


def _finish_translations_locked(run,payload,*,cache=None,owner=None):
    root,state=_state(run); request=_request(state["request"]); cache=_run_cache(cache or MenuMuseCache(),state)
    pending=_read(root/"translation-pending.json")
    result=_read(root/"result.json")
    # Pending validation, answer application and the next bounded pass all
    # read the same originals in this locked operation. Only translation
    # slots change, so reusing the exact prepared contexts/IDs is safe.
    slots=list(_keyed_translation_slots([*result["items"],*result.get("native_items",[])],
                                       request,state["source_locale"],state.get("source_attribution",{})))
    by_id={key:entry for _,_,_,entry,key in slots}
    if type(pending) is not dict or any(key not in by_id or by_id[key]!=entry for key,entry in pending.items()):
        raise ValueError("pending translation identity changed; run menu-prepare again")
    answers=_translation_answers(payload,pending)
    unresolved=set(state.get("translation_unresolved",[]))
    # The existing run lock is held throughout validation. Rejected stale
    # answers must not erase an already valid terminal retention marker.
    terminal=owner is not None and owner.marker["terminal_at"] is not None
    if terminal:
        owner.verify_terminal_records()
    idempotent=bool(terminal and not pending and not unresolved and
                    all(_text(_slot_value(item,field,index)) for item,field,index,_,_ in slots))
    if owner and not idempotent:
        owner.begin("translate")
    for key,entry in pending.items():
        answer=answers[key]
        if answer is None:
            unresolved.add(key)
        else:
            _cache_text(cache,request,entry,answer)
            unresolved.discard(key)
    for item,field,index,entry,key in slots:
        if key in answers and _slot_value(item,field,index) is None:
            _set_slot(item,field,index,answers[key])
    state["translation_unresolved"]=sorted(unresolved)
    if not idempotent:
        save(root/"request.json",state)
    if state.get("native_mode"):
        return _native_localized(root,state,result["items"],cache,typed_source=True,owner=owner,prepared_slots=slots,persist=not idempotent)
    # The previous validated result already contains precisely the native
    # rows, including the empty case. Do not normalize a second, different
    # list under the already-validated continuation identity.
    native_items=result.pop("native_items",[])
    return _localized(root,state,result,cache,current_translations=True,native_items=native_items,owner=owner,
                      prepared_slots=slots,persist=not idempotent)
