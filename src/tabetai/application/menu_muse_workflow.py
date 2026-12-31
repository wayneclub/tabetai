"""On-demand menu handoff: one selected restaurant, no model invocation."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import unicodedata
from tempfile import mkdtemp
from urllib.parse import urlsplit

from tabetai.application.menu_muse_assets import prepare_menu_muse_assets, continue_menu_muse_assets
from tabetai.application.menu_muse_cache import MenuAsset, MenuMuseRequest, MenuMuseCache, validate_muse_menu
from tabetai.domain.values import full_menu_items
from tabetai.domain.platforms import MAP_SOURCE
from tabetai.storage.private_file import save

MAX_JSON = 4 * 1024 * 1024
MAX_SOURCES = 16
MAX_BYTES = 12 * 1024 * 1024
CONTRACT = "muse-menu-v1"


def _read(path):
    path=Path(path)
    if path.is_symlink() or not path.is_file() or path.stat().st_size>MAX_JSON:
        raise ValueError("invalid local menu run record")
    def unique(pairs):
        out={}
        for k,v in pairs:
            if k in out: raise ValueError("duplicate menu JSON field")
            out[k]=v
        return out
    return json.loads(path.read_bytes(),object_pairs_hook=unique)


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
    key=str(place.get("id") or row["url"])
    return hashlib.sha256(json.dumps([row.get("market"),row["provider"],key],ensure_ascii=False).encode()).hexdigest()


def collect(row,read_detail=None,read_official=None):
    """Only selected provider/verified official records; no guest-gallery expansion."""
    links=[]; assets=[]; native=[]; warnings=[]; attribution={}
    source_complete=row.get("menu_status")=="complete"
    official_checked=False
    def add(data):
        for key in ("menu_url","official_menu_url","menu_links","menu_files","menu_photos","menu_board_urls"):
            raw=data.get(key) or []
            if isinstance(raw,str): raw=[raw]
            if not isinstance(raw,list): continue
            for item in raw:
                value=_url(item.get("url") if isinstance(item,dict) else item)
                if not value: continue
                if value not in links: links.append(value)
                original=(data.get("menu_asset_sources") or {}).get(value)
                attribution.setdefault(value,original if isinstance(original,dict) else {"provider":data.get("menu_provider") or data.get("provider") or row["provider"],"branch_url":data.get("url") or row["url"]})
                direct=urlsplit(value).path.lower().endswith((".pdf",".png",".jpg",".jpeg",".webp",".tif",".tiff"))
                if (key in ("menu_files","menu_photos","menu_board_urls") or direct) and value not in assets:
                    assets.append(value)
        values=[] if data.get("menu_hints_only") or data.get("menu_source") in ("popular_dishes","booking_upgrades") else data.get("menu_items") or full_menu_items(data)
        for item in values if isinstance(values,list) else []:
            if item not in native and len(native)<1000: native.append(item)
    add(row)
    # Existing complete source rows win; an explicitly requested menu may fill
    # the previously partial/link-only card via its exact provider page.
    if read_detail and (not native or row.get("menu_status")!="complete"):
        try:
            detail=read_detail(row)
            if isinstance(detail,dict) and detail and not detail.get("link_status") and not detail.get("_enrich_failed"):
                official_checked=(detail.get("menu_provider")=="official" or detail.get("menu_source")=="official_menu" or (row["provider"]==MAP_SOURCE and detail.get("_selected_menu_checked")))
                current=[] if detail.get("menu_hints_only") else detail.get("menu_items") or full_menu_items(detail)
                if current and not detail.get("menu_hints_only"):
                    # The current same-provider menu wins over a cached card
                    # price. A partial new snapshot is not proof of removal.
                    native.clear()
                    source_complete=detail.get("menu_status")=="complete"
                    if source_complete:
                        links.clear(); assets.clear()
                add(detail)
                if detail.get("menu_assets_partial") or detail.get("_menu_failed"):
                    warnings.append("provider exposes only partial menu assets")
            else:
                warnings.append("current provider detail unavailable; retained selected card source links")
        except (OSError,ValueError,RuntimeError): warnings.append("provider detail unavailable")
    if read_official and not official_checked and row.get("official_url") and (not native or not assets):
        try:
            detail=read_official(row)
            if isinstance(detail,dict): add({**detail,"menu_provider":"official"})
        except (OSError,ValueError,RuntimeError): warnings.append("official menu check unavailable")
    if len(assets)>MAX_SOURCES: warnings.append("menu asset source limit reached")
    return native,links,assets[:MAX_SOURCES],warnings,source_complete,{u:attribution[u] for u in links if u in attribution}


def _request(raw):
    return MenuMuseRequest(raw["restaurant_id"],raw["source_provider"],raw["locale"],raw["extraction_version"],tuple(MenuAsset(**{**a,"page_sha256":tuple(a.get("page_sha256",()))}) for a in raw["assets"]))


def _state(run):
    root=Path(run)
    if not root.is_absolute() or root.is_symlink() or not root.is_dir() or not root.name.startswith("menu-muse-"):
        raise ValueError("invalid menu run")
    return root,_read(root/"request.json")


def _task(run,state,batch,*,cache):
    request=_request(state["request"])
    known=state.get("known_pages",[])
    known_refs={(x["asset_id"],x["page"]) for x in known}
    original_ids={a.sha256:a.asset_id for a in request.assets}
    assets=[]
    delivered=set(state.get("delivered_tiles",[]))
    for asset in batch.get("assets",[]):
        refs={(original_ids.get(e["source_sha256"]),e["page"]) for e in asset["evidence"]}
        if not any(a is not None for a,_ in refs) or refs<=known_refs: continue
        delivered.add(asset["content_sha256"])
        assets.append({"id":asset["content_sha256"],"path":asset["path"],"regions":[{
            "asset_id":original_ids.get(e["source_sha256"]),"page":e["page"],"region":e["region"]} for e in asset["evidence"]]})
    state["delivered_tiles"]=sorted(delivered)
    save(run/"request.json",state)
    token=batch.get("continuation")
    return {"status":"review_required","run":str(run),"restaurant":state["restaurant"],"request":request.to_dict(),
            "assets":assets,"continuation":json.dumps(token,separators=(",",":")) if token else None,
            "native_items":state["native_items"] if batch.get("batch_offset")==0 else [],"native_document_rows":state.get("native_document_rows",[]) if batch.get("batch_offset")==0 else [],
            "known_pages":[{"asset_id":x["asset_id"],"page":x["page"],"items":len(x["items"])} for x in known],"source_links":state["links"],"source_attribution":state.get("source_attribution",{}),"warnings":state["warnings"],
            "task":"Read only uncached source pages. Preserve original name/price/notes; leave localized fields null for the separate compact translation cache. Do not copy known pages; the program merges them. After all batches submit inspected pages, unresolved reasons and original readings only. Continue when requested. Never infer safety.",
            "response_schema":{"schema_version":1,"request":request.to_dict(),"status":"partial | complete","inspected_pages":[{"asset_id":"s1","page":1}],"unresolved":[],"items":[{"name_original":"printed text","name_translation":None,"category_original":None,"price_status":"amount | range | market_price | included | not_shown | uncertain","amount_display":None,"currency_display":None,"price_display":None,"variant_original":None,"notes_original":[],"dietary":[],"sources":[{"asset_id":"s1","page":1}],"description_original":None,"description_translation":None,"price_qualifier_original":None,"availability_original":None,"channel_original":None,"category_order":None,"row_order":None}]},
            "complete":False,"menu_inventory_complete":False,"auto_publish":False}


def prepare(summary,index,lang,*,fetch,read_detail=None,read_official=None,cache=None):
    cache=cache or MenuMuseCache()
    path=Path(summary).resolve(); row=select(_read(path),index)
    native,links,urls,warnings,source_complete,attribution=collect(row,read_detail,read_official)
    # No paid inference or image reads for ordinary recommendation. Only this
    # explicit selection can materialize assets.
    if not urls or (native and source_complete):
        if native:
            return _native_response(path.parent,{**row,"menu_status":"complete" if source_complete else "partial"},lang,native,links,warnings,cache)
        return {"status":"link_only","restaurant":row["name"],"items":[],"source_links":links,"warnings":warnings,"complete":False,"auto_publish":False}
    run=Path(mkdtemp(prefix="menu-muse-",dir=path.parent)); raw=run/"source"; raw.mkdir(mode=0o700)
    sources=[]; aggregate=0
    for n,url in enumerate(urls,1):
        try:
            data=fetch(url,row)
            if not isinstance(data,bytes) or not 0<len(data)<=MAX_BYTES or aggregate+len(data)>64*1024*1024:
                raise ValueError("menu asset bounds")
            aggregate+=len(data)
            suffix=(".pdf" if data.startswith(b"%PDF-") else ".png" if data.startswith(b"\x89PNG\r\n\x1a\n") else ".jpg" if data.startswith(b"\xff\xd8\xff") else ".webp" if data.startswith(b"RIFF") and data[8:12]==b"WEBP" else ".tiff" if data.startswith((b"II*\x00",b"MM\x00*")) else None)
            if not suffix: raise ValueError("unsupported menu asset signature")
            dest=raw/f"source-{n:03d}{suffix}"
            with dest.open("xb") as f:f.write(data)
            sources.append({"path":str(dest),"source_url":url,"source_id":f"s{n}"})
        except (ValueError,OSError,RuntimeError): warnings.append(f"menu source unavailable: {url}")
    if not sources:
        return {"status":"native_partial" if native else "link_only","restaurant":row["name"],"items":native,
                "source_links":links,"warnings":warnings,"complete":False,"auto_publish":False}
    batch=prepare_menu_muse_assets(sources,run/"assets")
    for entry in sources: Path(entry["path"]).unlink()
    raw.rmdir()
    request_assets=[]; doc_rows=[]
    for group in batch["source_groups"]:
        pages=group.get("page_count")
        if not isinstance(pages,int) or not 1<=pages<=30:
            warnings.append("unprepared source page count"); continue
        ref=group["sources"][0]
        if sum(a.page_count for a in request_assets)+pages>30:
            warnings.append("source page bound reached"); continue
        hashes={x["page"]:x["sha256"] for x in batch.get("page_hashes",{}).get(group["content_sha256"],[])}
        page_hashes=tuple(hashes[n] for n in range(1,pages+1)) if len(hashes)==pages else ()
        request_assets.append(MenuAsset(ref["source_id"],ref["source_url"],group["content_sha256"],pages,page_hashes))
        if group.get("limitations") or group.get("unprepared_pages"):
            warnings.append("source has unprepared pages or visual limitations")
        for item in (group.get("native_text") or {}).get("items",[]):
            doc_rows.append({"asset_id":ref["source_id"],**{k:item.get(k) for k in ("page","name_original","category_original","amount_display","currency_display","price_display","variant_original","notes_original")}})
    if not request_assets:
        return {"status":"native_partial" if native else "link_only","restaurant":row["name"],"items":native,"source_links":links,"warnings":warnings,"complete":False,"auto_publish":False}
    request=MenuMuseRequest(_identity(row),row["provider"],lang,CONTRACT,tuple(request_assets))
    state={"request":request.to_dict(),"restaurant":row["name"],"links":links,"warnings":warnings,"native_items":native,"native_document_rows":doc_rows,"source_attribution":attribution,"inventory_complete":source_complete,"known_pages":[],"delivered_tiles":[],"source_locale":{"JP":"ja-JP","US":"en-US","KR":"ko-KR","TW":"zh-Hant"}.get(row.get("market"),"und")}
    for asset in request.assets:
        if not asset.page_sha256: continue
        for page in range(1,asset.page_count+1):
            if (prior:=cache.get_page(request,asset.asset_id,page)) is not None:
                state["known_pages"].append({"asset_id":asset.asset_id,"page":page,"items":prior["items"]})
    save(run/"request.json",state)
    if not warnings and (prior:=cache.get(request)) is not None and prior.complete:
        return _localized(run,state,prior.to_dict(),cache,status="cache_hit")
    if len(state["known_pages"])==sum(a.page_count for a in request.assets):
        payload={"schema_version":1,"request":request.to_dict(),"status":"complete","inspected_pages":[],"unresolved":[],"items":[]}
        return finish(run,payload,cache=cache)
    return _next_useful_batch(run,state,batch,cache)


def continuation(run,token,*,cache=None):
    root,state=_state(run)
    batch=continue_menu_muse_assets(root/"assets",json.loads(token))
    return _next_useful_batch(root,state,batch,cache or MenuMuseCache())


def _next_useful_batch(run,state,batch,cache):
    task=_task(run,state,batch,cache=cache)
    while not task["assets"] and task["continuation"]:
        batch=continue_menu_muse_assets(run/"assets",json.loads(task["continuation"]))
        task=_task(run,state,batch,cache=cache)
    return task


def _read_asset_manifest(path):
    path=Path(path)
    if path.is_symlink() or not path.is_file() or path.stat().st_size>12_000_000:
        raise ValueError("invalid asset manifest")
    manifest=json.loads(path.read_bytes())
    claimed=manifest.pop("run_id",None)
    actual=hashlib.sha256(json.dumps(manifest,ensure_ascii=False,separators=(",",":"),allow_nan=False).encode()).hexdigest()
    if claimed!=actual: raise ValueError("asset manifest changed")
    return manifest


def _text_id(field,text):
    return hashlib.sha256((field+"\0"+unicodedata.normalize("NFC",text)).encode()).hexdigest()[:32]


def _translate_items(items,request,source,cache):
    pending={}
    for item in items:
        for original,translated in (("name_original","name_translation"),("description_original","description_translation")):
            text=item.get(original)
            if not text: continue
            cache_fields={original:text}
            hit=cache.get_translation(request,cache_fields,source,request.locale,CONTRACT)
            if hit is not None: item[translated]=hit[original]
            elif item.get(translated):
                cache.put_translation(request,cache_fields,source,request.locale,CONTRACT,{original:item[translated]})
            elif source==request.locale or (source,request.locale) in (("ja-JP","ja"),("ko-KR","ko"),("en-US","en"),("zh-Hant","zh-TW")): item[translated]=text
            else: pending[_text_id(original,text)]={"field":original,"text":text}
    return pending


def _native_response(parent,row,locale,items,links,warnings,cache):
    # Native source rows never need image model reading. Their textual fields
    # share the same translation key contract as visually read menu rows.
    root=Path(mkdtemp(prefix="menu-muse-",dir=parent))
    request=MenuMuseRequest(_identity(row),row["provider"],locale,CONTRACT,
        (MenuAsset("native",row["url"],hashlib.sha256(json.dumps(items,ensure_ascii=False,sort_keys=True).encode()).hexdigest(),1),))
    source={"JP":"ja-JP","US":"en-US","KR":"ko-KR","TW":"zh-Hant"}.get(row.get("market"),"und")
    rows=[]
    for item in items:
        value=dict(item)
        value["name_original"]=value.get("name_original") or value.get("name")
        value["description_original"]=value.get("description_original") or value.get("desc_original") or value.get("description") or value.get("desc")
        if value.get("name_original"): rows.append(value)
    state={"native_mode":True,"request":request.to_dict(),"restaurant":row["name"],"source_locale":source,"links":links,"warnings":warnings,"complete":row.get("menu_status")=="complete" and not warnings}
    save(root/"request.json",state)
    return _native_localized(root,state,rows,cache)


def _native_localized(root,state,items,cache):
    request=_request(state["request"])
    pending=_translate_items(items,request,state["source_locale"],cache)
    save(root/"result.json",{"items":items})
    save(root/"translation-pending.json",pending)
    return {"status":"translation_required" if pending else "native", "run":str(root),"restaurant":state["restaurant"],
            "items":[] if pending else items,"translation_pending":pending,"target_locale":request.locale,"source_links":state["links"],"source_attribution":state.get("source_attribution",{}),"warnings":state["warnings"],"complete":state["complete"],"auto_publish":False}


def _localized(run,state,payload,cache,*,status="validated"):
    request=_request(state["request"])
    pending=_translate_items(payload["items"],request,state["source_locale"],cache)
    valid=validate_muse_menu(request,payload)
    save(run/"result.json",valid.to_dict())
    save(run/"translation-pending.json",pending)
    cache.put(request,valid.to_dict())
    return {"status":"translation_required" if pending else status,"run":str(run),"result":valid.to_dict() if not pending else None,
            "translation_pending":pending,"target_locale":request.locale,"restaurant":state["restaurant"],
            "native_items":state["native_items"],"source_links":state["links"],"source_attribution":state.get("source_attribution",{}),"warnings":state["warnings"],"complete":valid.complete,"menu_inventory_complete":bool(state.get("inventory_complete") and valid.complete and not state["warnings"]),"coverage_scope":"prepared_sources_only","auto_publish":False}


def finish(run,payload,*,cache=None):
    root,state=_state(run); request=_request(state["request"]); cache=cache or MenuMuseCache()
    if not isinstance(payload,dict) or payload.get("request")!=request.to_dict():
        raise ValueError("response request/source hash mismatch")
    source_partial=bool(state["warnings"])
    known={(x["asset_id"],x["page"]) for x in state["known_pages"]}
    inspected={(x["asset_id"],x["page"]) for x in payload.get("inspected_pages",[])}
    if known & inspected: raise ValueError("known pages are merged locally; do not repeat them")
    manifest=_read_asset_manifest(root/"assets"/"manifest.json")
    original_ids={a.sha256:a.asset_id for a in request.assets}
    required_tiles={}
    for asset in manifest["assets"]:
        for evidence in asset["evidence"]:
            ref=(original_ids.get(evidence["source_sha256"]),evidence["page"])
            required_tiles.setdefault(ref,set()).add(asset["content_sha256"])
    delivered=set(state.get("delivered_tiles",[]))
    for ref in inspected:
        if ref not in required_tiles or not required_tiles[ref]<=delivered:
            raise ValueError("source page has missing or undelivered visual regions")
    for item in payload.get("items",[]):
        for ref in item.get("sources",[]):
            key=(ref["asset_id"],ref["page"])
            if key not in inspected or (ref.get("tile_id") and ref["tile_id"] not in required_tiles.get(key,set())):
                raise ValueError("new item must reference a delivered source page/tile")
    merged={**payload,"items":[*payload.get("items",[]),*(item for x in state["known_pages"] for item in x["items"])],
            "inspected_pages":[*payload.get("inspected_pages",[]),*({"asset_id":a,"page":p} for a,p in sorted(known))]}
    merged["items"].sort(key=lambda x:(x["sources"][0]["asset_id"],x["sources"][0]["page"],x.get("category_order") or 9999,x.get("row_order") or 9999))
    reviewed=validate_muse_menu(request,merged)
    # A fully reviewed prepared subset can be reused even when the upstream
    # inventory itself is partial. Do not upgrade that subset to a full menu.
    if source_partial and reviewed.complete:
        merged={**reviewed.to_dict(),"status":"partial","unresolved":[*state["warnings"]]}
    result=validate_muse_menu(request,merged)
    if reviewed.complete:
        values=reviewed.to_dict()
        for asset in request.assets:
            if not asset.page_sha256: continue
            for page in range(1,asset.page_count+1):
                if (asset.asset_id,page) in known: continue
                items=[{**item,"sources":[s for s in item["sources"] if (s["asset_id"],s["page"])==(asset.asset_id,page)]} for item in values["items"] if any((s["asset_id"],s["page"])==(asset.asset_id,page) for s in item["sources"])]
                if items:
                    cache.put_page(request,asset.asset_id,page,{"schema_version":1,"request":request.to_dict(),"status":"complete","inspected_pages":[{"asset_id":asset.asset_id,"page":page}],"unresolved":[],"items":items})
    return _localized(root,state,result.to_dict(),cache)


def finish_translations(run,payload,*,cache=None):
    root,state=_state(run); request=_request(state["request"]); cache=cache or MenuMuseCache()
    pending=_read(root/"translation-pending.json")
    if not isinstance(payload,dict) or set(payload)!=set(pending): raise ValueError("translations must match all pending text ids")
    result=_read(root/"result.json")
    for key,entry in pending.items():
        original,text=entry["field"],entry["text"]
        translated="name_translation" if original=="name_original" else "description_translation"
        cache.put_translation(request,{original:text},state["source_locale"],request.locale,CONTRACT,{original:payload[key]})
        for item in result["items"]:
            if item.get(original)==text: item[translated]=payload[key]
    return _native_localized(root,state,result["items"],cache) if state.get("native_mode") else _localized(root,state,result,cache)
