"""On-demand menu handoff: one selected restaurant, no model invocation."""
from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
import re
from tempfile import mkdtemp
from urllib.parse import urlsplit

from tabetai.application.menu_muse_assets import prepare_menu_muse_assets, continue_menu_muse_assets
from tabetai.application.menu_muse_refresh import MenuImageRefresh
from tabetai.application.menu_muse_cache import (
    MenuAsset, MenuMuseRequest, MenuMuseCache, validate_muse_menu,
    TRANSLATABLE_FIELDS, TRANSLATION_FIELDS, recognition_item,
)
from tabetai.domain.market_food import BUNDLED
from tabetai.localization.menu_translation import canonical_locale, exact_food_label, exact_text, locale_matches
from tabetai.domain.values import full_menu_items
from tabetai.domain.platforms import MAP_SOURCE
from tabetai.storage.private_file import save

MAX_JSON = 4 * 1024 * 1024
MAX_SOURCES = 16
MAX_BYTES = 12 * 1024 * 1024
CONTRACT = "muse-menu-v1"
TRANSLATION_POLICY = "menu-text-v2"
MAX_TRANSLATION_FIELDS = 100
MAX_TRANSLATION_CHARS = 12_000
MAX_TRANSLATION_BYTES = 64_000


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
    if read_official and not official_checked and row.get("official_url") and not (native and source_complete) and (not native or not assets):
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
            "response_schema":{"schema_version":1,"request":request.to_dict(),"status":"partial | complete","inspected_pages":[{"asset_id":"s1","page":1}],"unresolved":[],"items":[{"name_original":"printed text","name_translation":None,"category_original":None,"price_status":"amount | range | market_price | included | not_shown | uncertain","amount_display":None,"currency_display":None,"price_display":None,"variant_original":None,"notes_original":[],"dietary":[],"sources":[{"asset_id":"s1","page":1}],"description_original":None,"description_translation":None,"price_qualifier_original":None,"availability_original":None,"channel_original":None,"category_order":None,"row_order":None,"source_locale":None}]},
            "complete":False,"menu_inventory_complete":False,"auto_publish":False}


def prepare(summary,index,lang,*,fetch,read_detail=None,read_official=None,cache=None,fetch_response=None):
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
    refresh=MenuImageRefresh(cache,_identity(row),row["provider"],lang,CONTRACT,attribution,fetch_response)
    sources=[]; aggregate=0
    for n,url in enumerate(urls,1):
        try:
            data=refresh.read(url,row,f"s{n}",fetch)
            if data is None and f"s{n}" in refresh.reused: continue
            if not isinstance(data,bytes) or not 0<len(data)<=MAX_BYTES or aggregate+len(data)>64*1024*1024:
                raise ValueError("menu asset bounds")
            aggregate+=len(data)
            suffix=(".pdf" if data.startswith(b"%PDF-") else ".png" if data.startswith(b"\x89PNG\r\n\x1a\n") else ".jpg" if data.startswith(b"\xff\xd8\xff") else ".webp" if data.startswith(b"RIFF") and data[8:12]==b"WEBP" else ".tiff" if data.startswith((b"II*\x00",b"MM\x00*")) else None)
            if not suffix: raise ValueError("unsupported menu asset signature")
            dest=raw/f"source-{n:03d}{suffix}"
            with dest.open("xb") as f:f.write(data)
            sources.append({"path":str(dest),"source_url":url,"source_id":f"s{n}"})
        except (ValueError,OSError,RuntimeError): warnings.append(f"menu source unavailable: {url}")
    if not sources and not refresh.reused:
        shutil.rmtree(raw)
        run.rmdir()
        return {"status":"native_partial" if native else "link_only","restaurant":row["name"],"items":native,
                "source_links":links,"warnings":warnings,"complete":False,"auto_publish":False}
    try:
        batch=prepare_menu_muse_assets(sources,run/"assets",allow_empty=bool(refresh.reused))
    finally:
        shutil.rmtree(raw)
    request_assets=[]; doc_rows=[]
    for group in batch["source_groups"]:
        pages=group.get("page_count")
        if not isinstance(pages,int) or not 1<=pages<=30:
            warnings.append("unprepared source page count"); continue
        ref=group["sources"][0]
        hashes={x["page"]:x["sha256"] for x in batch.get("page_hashes",{}).get(group["content_sha256"],[])}
        page_hashes=tuple(hashes[n] for n in range(1,pages+1)) if len(hashes)==pages else ()
        asset=MenuAsset(ref["source_id"],ref["source_url"],group["content_sha256"],pages,page_hashes)
        request_assets.append(asset)
        refresh.observe(group,asset,sources)
        if group.get("limitations") or group.get("unprepared_pages"):
            warnings.append("source has unprepared pages or visual limitations")
        for item in (group.get("native_text") or {}).get("items",[]):
            doc_rows.append({"asset_id":ref["source_id"],**{k:item.get(k) for k in ("page","name_original","category_original","amount_display","currency_display","price_display","variant_original","notes_original")}})
    bounded=[]
    for asset in refresh.merge_assets(request_assets):
        if sum(a.page_count for a in bounded)+asset.page_count>30:
            warnings.append("source page bound reached"); continue
        bounded.append(asset)
    request_assets=bounded
    accepted_ids={a.asset_id for a in request_assets}
    doc_rows=[item for item in doc_rows if item["asset_id"] in accepted_ids]
    if not request_assets:
        return {"status":"native_partial" if native else "link_only","restaurant":row["name"],"items":native,"source_links":links,"warnings":warnings,"complete":False,"auto_publish":False}
    request=MenuMuseRequest(_identity(row),row["provider"],lang,CONTRACT,tuple(request_assets))
    state={"request":request.to_dict(),"restaurant":row["name"],"links":links,"warnings":warnings,"native_items":native,"native_document_rows":doc_rows,"source_attribution":attribution,"inventory_complete":source_complete,"known_pages":[],"delivered_tiles":[],"source_locale":canonical_locale(row.get("menu_source_locale"))}
    for asset in request.assets:
        if not asset.page_sha256: continue
        revalidated=refresh.known_pages(asset)
        if revalidated:
            state["known_pages"].extend(revalidated)
            continue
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


def _text_id(entry, target_locale):
    identity={**entry,"text":exact_text(entry["text"]),"target_locale":canonical_locale(target_locale),
              "policy":TRANSLATION_POLICY}
    return hashlib.sha256(json.dumps(identity,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()).hexdigest()[:32]


def _text(value):
    return value if isinstance(value,str) and value.strip() and len(value)<=1000 and not any(ord(c)<32 and c not in "\n\t" for c in value) else None


def _translation_context(item, field, request, attribution):
    # The section and service channel disambiguate short labels. A description
    # can distinguish two names with identical lettering. Price, layout and
    # asset revision never enter the translation identity.
    asset_urls={a.asset_id:a.source_url for a in request.assets}
    source_providers={entry.get("provider") for ref in item.get("sources",[]) if isinstance(ref,dict)
                      if isinstance(entry:=attribution.get(asset_urls.get(ref.get("asset_id"))),dict)}
    provider=item.get("source_provider") or (next(iter(source_providers)) if len(source_providers)==1 else request.source_provider)
    values={"provider":provider,"channel":item.get("channel_original") or item.get("menu_group"),"menu":item.get("menu")}
    if field!="category_original": values["section"]=item.get("category_original")
    if field=="name_original": values["description"]=item.get("description_original")
    elif field not in ("category_original","channel_original"): values["name"]=item.get("name_original")
    return {key:exact_text(value) for key,value in values.items() if _text(value)}


def _translation_slots(items,request,source,attribution):
    """Yield one independently cacheable original field or note, not entire rows."""
    for item in items:
        locale=canonical_locale(item.get("source_locale") or source)
        for field,translation in zip(TRANSLATABLE_FIELDS,TRANSLATION_FIELDS):
            value=item.get(field)
            context=_translation_context(item,field,request,attribution)
            if field=="notes_original":
                if not isinstance(value,list) or not value: continue
                if not isinstance(item.get(translation),list) or len(item[translation])!=len(value):
                    item[translation]=[None]*len(value)
                for index,note in enumerate(value):
                    if _text(note): yield item,translation,index,{"field":field,"text":exact_text(note),"source_locale":locale,"context":context}
            elif _text(value):
                yield item,translation,None,{"field":field,"text":exact_text(value),"source_locale":locale,"context":context}
        if _text(note:=item.get("section_note")):
            context=_translation_context(item,"category_original",request,attribution)
            if _text(section:=item.get("category_original")): context["section"]=exact_text(section)
            yield item,"section_note_translation",None,{"field":"notes_original","text":exact_text(note),"source_locale":locale,"context":context}
        yield from _option_slots(item,request,locale,attribution)


def _option_slots(item,request,locale,attribution):
    """Localize native options separately, retaining every original and price."""
    base=_translation_context(item,"variant_original",request,attribution)
    for collection in ("options","choices","variations"):
        options=item.get(collection)
        if not isinstance(options,list) or not options: continue
        translated=collection+"_translation"
        if not isinstance(item.get(translated),list) or len(item[translated])!=len(options):
            item[translated]=[None]*len(options)
        for index,option in enumerate(options):
            if _text(option):
                yield item,translated,index,{"field":"variant_original","text":exact_text(option),"source_locale":locale,"context":base}
            if not isinstance(option,dict): continue
            if not isinstance(item[translated][index],dict): item[translated][index]={}
            localized=item[translated][index]
            context={**base,**({"option_group":exact_text(option["group"])} if _text(option.get("group")) else {})}
            for key,field in (("name","variant_original"),("description","description_original"),("group","category_original")):
                value=option.get(key)
                if not _text(value): continue
                sense={**context,**({"option":exact_text(option["name"])} if key=="description" and _text(option.get("name")) else {})}
                yield localized,key,None,{"field":field,"text":exact_text(value),"source_locale":locale,"context":sense}


def _slot_value(item,field,index):
    return item.get(field) if index is None else item[field][index]


def _set_slot(item,field,index,value):
    if index is None: item[field]=value
    else: item[field][index]=value


def _cache_text(cache,request,entry,value=None):
    field,text,source=entry["field"],entry["text"],entry["source_locale"]
    note=field=="notes_original"
    original={field:[text] if note else text}
    args=(request,original,source,request.locale,TRANSLATION_POLICY)
    if value is not None:
        cache.put_translation(*args,{field:[value] if note else value},context=entry["context"])
        return value
    result=cache.get_translation(*args,context=entry["context"])
    return (result[field][0] if note else result[field]) if result is not None else None


def _translate_items(items,request,source,cache,*,attribution=None,accept_prefilled=True,typed_source=False):
    pending={}
    chars=0
    size=0
    target=canonical_locale(request.locale)
    for item,field,index,entry in _translation_slots(items,request,source,attribution or {}):
        text,locale=entry["text"],entry["source_locale"]
        supplied=_text(_slot_value(item,field,index)) if accept_prefilled else None
        # Native prefilled fields have explicit source-locale provenance. A
        # current legacy visual response may contain a supplied translation,
        # but never let a previous full reading override the new policy.
        if typed_source and supplied:
            chosen=supplied
        elif locale_matches(locale,target):
            chosen=text
        elif entry["field"]=="name_original" and (known:=exact_food_label(text,locale,target,BUNDLED.entities)):
            chosen=known
        else:
            chosen=_cache_text(cache,request,entry)
            if chosen is None and supplied: chosen=_cache_text(cache,request,entry,supplied)
        _set_slot(item,field,index,chosen)
        if chosen is None:
            key=_text_id(entry,target)
            entry_bytes=len(json.dumps({key:entry},ensure_ascii=False,separators=(",",":")).encode("utf-8"))+1
            if (key not in pending and len(pending)<MAX_TRANSLATION_FIELDS
                    and chars+len(text)<=MAX_TRANSLATION_CHARS and size+entry_bytes<=MAX_TRANSLATION_BYTES):
                pending[key]=entry
                chars+=len(text)
                size+=entry_bytes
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
    if not official: value.pop("section_note_translation",None)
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
            value[translated]=provided if official and isinstance(provided,list) and len(provided)==len(value[original]) and all(_text(note) for note in provided) else None
            continue
        value[original]=_text(source) or next((_text(value.get(name)) for name in original_names if _text(value.get(name))),None)
        candidate=_text(item.get(translated))
        if not candidate and explicit:
            candidate=next((_text(item.get(name)) for name in _NATIVE_LOCALIZED.get(translated,()) if _text(item.get(name))),None)
        # A provider fallback that simply repeats another language is not a
        # localized source field. Identity in the same language needs no cache.
        declared_fields=item.get("translation_fields")
        field_declared=not isinstance(declared_fields,list) or translated in declared_fields
        value[translated]=candidate if official and field_declared and candidate and (candidate!=value[original] or locale_matches(value.get("source_locale"),target)) else None
    return value


def _native_response(parent,row,locale,items,links,warnings,cache):
    # Native source rows never need image model reading. Their textual fields
    # share the same translation key contract as visually read menu rows.
    root=Path(mkdtemp(prefix="menu-muse-",dir=parent))
    request=MenuMuseRequest(_identity(row),row["provider"],locale,CONTRACT,
        (MenuAsset("native",row["url"],hashlib.sha256(json.dumps(items,ensure_ascii=False,sort_keys=True).encode()).hexdigest(),1),))
    source=canonical_locale(row.get("menu_source_locale"))
    rows=[value for item in items if isinstance(item,dict) if (value:=_native_item(item,locale)).get("name_original")]
    state={"native_mode":True,"request":request.to_dict(),"restaurant":row["name"],"source_locale":source,"links":links,"warnings":warnings,"complete":row.get("menu_status")=="complete" and not warnings}
    save(root/"request.json",state)
    return _native_localized(root,state,rows,cache,typed_source=True)


def _native_localized(root,state,items,cache,*,typed_source=False):
    request=_request(state["request"])
    pending=_translate_items(items,request,state["source_locale"],cache,typed_source=typed_source)
    save(root/"result.json",{"items":items})
    save(root/"translation-pending.json",pending)
    return {"status":"translation_required" if pending else "native", "run":str(root),"restaurant":state["restaurant"],
            "items":[] if pending else items,"translation_pending":pending,"target_locale":request.locale,"source_links":state["links"],"source_attribution":state.get("source_attribution",{}),"warnings":state["warnings"],"complete":state["complete"],"auto_publish":False}


def _localized(run,state,payload,cache,*,status="validated",current_translations=False):
    request=_request(state["request"])
    pending=_translate_items(payload["items"],request,state["source_locale"],cache,attribution=state.get("source_attribution"),accept_prefilled=status!="cache_hit",typed_source=current_translations)
    valid=validate_muse_menu(request,payload)
    save(run/"result.json",valid.to_dict())
    save(run/"translation-pending.json",pending)
    # Keep recognition independent of locale and policy; do not duplicate
    # target text in the recognition cache.
    recognized=valid.to_dict()
    recognized["items"]=[recognition_item(item) for item in recognized["items"]]
    if status!="cache_hit" and not current_translations:
        cache.put(request,recognized)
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
    if any(_text(value) is None or any(ord(c)<32 and c not in "\n\t" for c in value) for value in payload.values()):
        raise ValueError("invalid translated menu text")
    result=_read(root/"result.json")
    slots=list(_translation_slots(result["items"],request,state["source_locale"],state.get("source_attribution",{})))
    by_id={_text_id(entry,request.locale):entry for _,_,_,entry in slots}
    if any(key not in by_id or by_id[key]!=entry for key,entry in pending.items()):
        raise ValueError("pending translation identity changed; run menu-prepare again")
    for key,entry in pending.items():
        _cache_text(cache,request,entry,payload[key])
    for item,field,index,entry in slots:
        key=_text_id(entry,request.locale)
        if key in payload: _set_slot(item,field,index,payload[key])
    return _native_localized(root,state,result["items"],cache,typed_source=True) if state.get("native_mode") else _localized(root,state,result,cache,current_translations=True)
