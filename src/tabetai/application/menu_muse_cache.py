"""Validated, local-only cache for menu readings produced by Muse itself.

No image processing or model invocation. Validation checks shape, provenance,
price representation and coverage claims; it cannot verify the model's reading
of a source image or independently establish a dietary/allergen claim.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import re
import stat
import time
import unicodedata
from typing import Literal
from urllib.parse import urlsplit

from tabetai.storage.private_file import save
from tabetai.localization.menu_translation import canonical_locale

SCHEMA_VERSION = 1
MAX_ASSETS = 30
MAX_PAGES = 30
MAX_ITEMS = 1000
MAX_FILE_BYTES = 4 * 1024 * 1024
MAX_TTL_SECONDS = 30 * 24 * 60 * 60
DEFAULT_TTL_SECONDS = 7 * 24 * 60 * 60
TRANSLATABLE_FIELDS = ("name_original", "description_original", "category_original", "variant_original",
                       "notes_original", "price_qualifier_original", "availability_original", "channel_original")
TRANSLATION_FIELDS = tuple(field.replace("_original", "_translation") for field in TRANSLATABLE_FIELDS)


def recognition_item(item):
    """A page or menu reading is never the owner of target-language text."""
    return {**item, **{field: None for field in TRANSLATION_FIELDS}}



def _text(value, name, limit=1000, nullable=False):
    if value is None and nullable:
        return None
    if (type(value) is not str or not value.strip() or len(value) > limit
            or any((ord(c) < 32 and c not in "\n\t") or 0xD800<=ord(c)<=0xDFFF for c in value)):
        raise ValueError(f"invalid {name}")
    return value


def _fields(value, fields, label):
    if type(value) is not dict or set(value) != set(fields):
        raise ValueError(f"invalid {label} fields")
    return value


def _integer(value, label, upper):
    if type(value) is not int or not 1 <= value <= upper:
        raise ValueError(f"invalid {label}")
    return value


def _url(value):
    value = _text(value,"source URL",2048)
    try:
        parts = urlsplit(value)
        if (parts.scheme != "https" or not parts.hostname or parts.username is not None
                or parts.password is not None or parts.fragment or any(c.isspace() for c in value)):
            raise ValueError
        if parts.port not in (None,443):
            raise ValueError
    except ValueError as exc:
        raise ValueError("invalid public HTTPS source URL") from exc
    # Cache never fetches this URL. Reject credentials and non-public examples
    # rather than implying links are verified simply by validating syntax.
    if ("." not in parts.hostname or parts.hostname.lower().endswith(".local")
            or parts.hostname.lower()=="localhost"):
        raise ValueError("invalid public HTTPS source hostname")
    return value


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",",":"), allow_nan=False)


def _unique_object(pairs):
    result = {}
    for key,value in pairs:
        if key in result:
            raise ValueError("duplicate JSON object key")
        result[key]=value
    return result


def _bounded_payload(value):
    try:
        data = _json(value).encode("utf-8")
    except (TypeError,ValueError,RecursionError,UnicodeError) as exc:
        raise ValueError("invalid menu JSON") from exc
    if len(data)>MAX_FILE_BYTES:
        raise ValueError("menu JSON exceeds bound")
    return data


@dataclass(frozen=True)
class MenuAsset:
    asset_id: str
    source_url: str
    sha256: str
    page_count: int
    page_sha256: tuple[str,...] = ()
    scope_sha256: str = ""

    def __post_init__(self):
        _text(self.asset_id,"asset id",200)
        _url(self.source_url)
        if type(self.sha256) is not str or not re.fullmatch("[0-9a-f]{64}",self.sha256):
            raise ValueError("invalid SHA-256")
        _integer(self.page_count,"page count",MAX_PAGES)
        if (type(self.page_sha256) is not tuple or (self.page_sha256 and len(self.page_sha256)!=self.page_count)
                or any(type(h) is not str or not re.fullmatch("[0-9a-f]{64}",h) for h in self.page_sha256)):
            raise ValueError("invalid trusted page hashes")
        if type(self.scope_sha256) is not str or (self.scope_sha256 and not re.fullmatch("[0-9a-f]{64}",self.scope_sha256)):
            raise ValueError("invalid source scope hash")

    def to_dict(self):
        result=asdict(self)
        if self.page_sha256:
            result["page_sha256"]=list(self.page_sha256)
        else:
            result.pop("page_sha256")
        if not self.scope_sha256:
            result.pop("scope_sha256")
        return result


@dataclass(frozen=True)
class MenuMuseRequest:
    restaurant_id: str
    source_provider: str
    locale: str
    extraction_version: str
    assets: tuple[MenuAsset,...]

    def __post_init__(self):
        for value,name in ((self.restaurant_id,"restaurant id"),(self.source_provider,"provider"),
                           (self.extraction_version,"extraction version")):
            _text(value,name,200)
        if type(self.locale) is not str or not re.fullmatch(r"[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8}){0,3}",self.locale):
            raise ValueError("invalid locale")
        if (type(self.assets) is not tuple or not 1<=len(self.assets)<=MAX_ASSETS
                or any(type(asset) is not MenuAsset for asset in self.assets)
                or sum(a.page_count for a in self.assets)>MAX_PAGES
                or len({a.asset_id for a in self.assets})!=len(self.assets)):
            raise ValueError("invalid request assets")
        object.__setattr__(self,"assets",tuple(sorted(self.assets,key=lambda a:a.asset_id)))

    def to_dict(self):
        return {"restaurant_id":self.restaurant_id,"source_provider":self.source_provider,
                "locale":self.locale,"extraction_version":self.extraction_version,
                "assets":[a.to_dict() for a in self.assets]}

    @property
    def key(self):
        return sha256(_json({"schema_version":SCHEMA_VERSION,"request":self.to_dict()}).encode()).hexdigest()

    @property
    def restaurant_key(self):
        return sha256(self.restaurant_id.encode()).hexdigest()


@dataclass(frozen=True, order=True)
class SourceRef:
    asset_id: str
    page: int


@dataclass(frozen=True)
class ItemSource:
    asset_id: str
    page: int
    tile_id: str | None = None
    tile_order: int | None = None

    def to_dict(self):
        result={"asset_id":self.asset_id,"page":self.page}
        if self.tile_id is not None:
            result.update(tile_id=self.tile_id,tile_order=self.tile_order)
        return result


@dataclass(frozen=True)
class DietaryReading:
    label_original: str
    state: Literal["explicit","uncertain"]
    evidence_original: str | None


@dataclass(frozen=True)
class MenuMuseItem:
    name_original: str
    name_translation: str | None
    category_original: str | None
    price_status: Literal["amount","range","starting_price","up_to_price","market_price","included","not_shown","uncertain"]
    amount_display: str | None
    currency_display: str | None
    price_display: str | None
    variant_original: str | None
    notes_original: tuple[str,...]
    dietary: tuple[DietaryReading,...]
    sources: tuple[ItemSource,...]
    description_original: str | None = None
    description_translation: str | None = None
    price_qualifier_original: str | None = None
    availability_original: str | None = None
    channel_original: str | None = None
    category_order: int | None = None
    row_order: int | None = None
    category_translation: str | None = None
    variant_translation: str | None = None
    notes_translation: tuple[str | None, ...] | None = None
    price_qualifier_translation: str | None = None
    availability_translation: str | None = None
    channel_translation: str | None = None
    source_locale: str | None = None

    def to_dict(self):
        return {**asdict(self),"notes_original":list(self.notes_original),
                "dietary":[asdict(d) for d in self.dietary],"sources":[s.to_dict() for s in self.sources],
                "notes_translation":list(self.notes_translation) if self.notes_translation is not None else None}


@dataclass(frozen=True)
class MenuMuseResult:
    request: MenuMuseRequest
    status: Literal["complete","partial"]
    inspected_pages: tuple[SourceRef,...]
    unresolved: tuple[str,...]
    items: tuple[MenuMuseItem,...]

    @property
    def complete(self):
        return self.status=="complete"

    def to_dict(self):
        return {"schema_version":SCHEMA_VERSION,"request":self.request.to_dict(),
                "status":self.status,"inspected_pages":[asdict(p) for p in self.inspected_pages],
                "unresolved":list(self.unresolved),"items":[i.to_dict() for i in self.items]}


def _refs(value, assets):
    if type(value) is not list or len(value)>MAX_PAGES:
        raise ValueError("invalid source refs")
    result=set()
    for raw in value:
        obj=_fields(raw,("asset_id","page"),"source ref")
        asset_id=_text(obj["asset_id"],"asset id",200)
        if asset_id not in assets:
            raise ValueError("unknown source asset")
        page=_integer(obj["page"],"source page",assets[asset_id].page_count)
        result.add(SourceRef(asset_id,page))
    return tuple(sorted(result))


def _item_refs(value, assets):
    if type(value) is not list or not 1<=len(value)<=120:
        raise ValueError("invalid item source refs")
    result=[]
    for raw in value:
        if type(raw) is not dict or set(raw) not in ({"asset_id","page"},{"asset_id","page","tile_id","tile_order"}):
            raise ValueError("invalid item source fields")
        ref=_refs([{"asset_id":raw["asset_id"],"page":raw["page"]}],assets)[0]
        tile=raw.get("tile_id")
        order=raw.get("tile_order")
        if "tile_id" in raw:
            _text(tile,"tile id",200)
            _integer(order,"tile order",120)
        item=ItemSource(ref.asset_id,ref.page,tile,order)
        if item not in result:
            result.append(item)
    return tuple(sorted(result,key=lambda r:(r.asset_id,r.page,r.tile_order or 0,r.tile_id or "")))


def _strings(value, label, max_count=30):
    if type(value) is not list or len(value)>max_count:
        raise ValueError(f"invalid {label}")
    return tuple(dict.fromkeys(_text(x,label) for x in value))


# Bounds preserve the printed price but never assert one exact amount.
# Match recognized source wording only; do not guess a bound from unknown text.
_START_BOUND = re.compile(r"\b(?:from|starting at|starting from|and up|at least|minimum|desde|a partir de|à partir de)\b|起價|起价|起|から|より|以上|부터|이상|最低|최저", re.I)
_UPPER_BOUND = re.compile(r"\b(?:up to|maximum|at most|hasta|jusqu['’]à)\b|最高|まで|以下|以内|以內|까지|이하|최고", re.I)
_PRICE_RANGE = re.compile(r"\d[^\n]*(?:[-–—−~〜至到]|\bto\b)\s*[^\d\n]*\d", re.I)


def _bound_kind(text):
    value=unicodedata.normalize("NFKC",text or "").casefold().strip(" :")
    if _START_BOUND.fullmatch(value) or value in ("~","〜","+"):
        return "starting_price"
    if _UPPER_BOUND.fullmatch(value):
        return "up_to_price"
    return None


def _qualifies_amount(display,amount,currency):
    # Detect a bound attached to the claimed amount, not a quantity qualifier
    # elsewhere, e.g. "minimum 2 orders, $8" is not a starting price.
    value=unicodedata.normalize("NFKC",display or "").casefold()
    number=re.escape(unicodedata.normalize("NFKC",amount or ""))
    unit=(re.escape(unicodedata.normalize("NFKC",currency).casefold()) if currency else
          r"(?:us\$|nt\$|hk\$|[$¥₩€£]|usd|twd|jpy|krw|円|元|원)")
    monetary=r"(?:"+unit+r"\s*)?"+number+r"(?:\s*"+unit+r")?"
    for marker in (_START_BOUND,_UPPER_BOUND):
        for found in marker.finditer(value):
            if (re.match(r"\s*:?\s*"+monetary+r"(?![\d.,])",value[found.end():])
                    or re.search(r"(?<![\d.,])"+monetary+r"\s*$",value[:found.start()])):
                return True
    return bool(re.search(r"(?<![\d.,])"+monetary+r"\s*[~〜+]\s*$",value))


def _price_range(text):
    return bool(_PRICE_RANGE.search(unicodedata.normalize("NFKC",text or "")))


def _item(raw, assets, inspected):
    keys = ("name_original","name_translation","category_original","price_status",
            "amount_display","currency_display","price_display","variant_original","notes_original",
            "dietary","sources")
    optional=("description_original","description_translation","price_qualifier_original",
              "availability_original","channel_original","category_order","row_order","source_locale",
              "category_translation","variant_translation","notes_translation","price_qualifier_translation",
              "availability_translation","channel_translation")
    if type(raw) is not dict or not set(keys)<=set(raw)<=set(keys+optional):
        raise ValueError("invalid menu item fields")
    raw={**dict.fromkeys(optional),**raw}
    values={name:_text(raw[name],name,nullable=(name!="name_original")) for name in
            ("name_original","name_translation","category_original","amount_display","currency_display",
             "price_display","variant_original","description_original","description_translation",
             "price_qualifier_original","availability_original","channel_original","category_translation",
             "variant_translation","price_qualifier_translation","availability_translation","channel_translation")}
    price_status=raw["price_status"]
    if price_status not in ("amount","range","starting_price","up_to_price","market_price","included","not_shown","uncertain"):
        raise ValueError("invalid price status")
    amount,currency,display=(values[k] for k in ("amount_display","currency_display","price_display"))
    qualifier=values["price_qualifier_original"]
    if price_status=="amount":
        if _bound_kind(qualifier) or (amount and _qualifies_amount(display,amount,currency)):
            raise ValueError("qualified price cannot assert an exact amount")
        if not amount or not display or not re.fullmatch(r"[0-9０-９]+(?:[,，.．\u00a0 ]+[0-9０-９]+)*",amount) or amount not in display:
            raise ValueError("invalid displayed amount")
        if currency is not None and (len(currency)>12 or currency not in display):
            raise ValueError("currency must be shown in original price")
    elif price_status=="range":
        if amount is not None or not display or not _price_range(display):
            raise ValueError("range needs exact display and no single amount")
        if currency is not None and (len(currency)>12 or currency not in display):
            raise ValueError("currency must be shown in original range")
    elif price_status in ("starting_price","up_to_price"):
        if (amount is not None or not display or not re.search(r"\d",display)
                or not qualifier or qualifier not in display or _bound_kind(qualifier)!=price_status
                or _price_range(display)):
            raise ValueError("bound needs printed qualifier and display, not an exact amount")
        if currency is not None and (len(currency)>12 or currency not in display):
            raise ValueError("currency must be shown in original bound")
    elif amount is not None or currency is not None:
        raise ValueError("non-numeric status cannot assert numeric amount or currency")
    if price_status=="market_price" and display is None:
        raise ValueError("market price must retain source wording")
    if price_status=="not_shown" and display is not None:
        raise ValueError("unshown price cannot have displayed text")
    diet=[]
    if type(raw["dietary"]) is not list or len(raw["dietary"])>30:
        raise ValueError("invalid dietary readings")
    for entry in raw["dietary"]:
        entry=_fields(entry,("label_original","state","evidence_original"),"dietary reading")
        label=_text(entry["label_original"],"dietary label",200)
        state=entry["state"]
        evidence=_text(entry["evidence_original"],"dietary evidence",nullable=True)
        if state not in ("explicit","uncertain") or (state=="explicit" and evidence is None):
            raise ValueError("explicit dietary reading requires printed source evidence")
        reading=DietaryReading(label,state,evidence)
        if reading not in diet:
            diet.append(reading)
    refs=_item_refs(raw["sources"],assets)
    scopes={assets[ref.asset_id].scope_sha256 for ref in refs if assets[ref.asset_id].scope_sha256}
    if len(scopes)>1:
        raise ValueError("one menu row cannot merge independent source scopes")
    if not {SourceRef(r.asset_id,r.page) for r in refs}<=inspected:
        raise ValueError("menu item must reference inspected source page")
    for original, translated in zip(TRANSLATABLE_FIELDS, TRANSLATION_FIELDS):
        if original != "notes_original" and values[original] is None and values[translated] is not None:
            raise ValueError("translated field requires original text")
    notes = _strings(raw["notes_original"], "note")
    localized_notes = raw["notes_translation"]
    if localized_notes is not None:
        if type(localized_notes) is not list or len(localized_notes) != len(notes):
            raise ValueError("translated notes must match original notes")
        localized_notes = tuple(_text(note, "translated note", nullable=True) for note in localized_notes)
    source_locale = raw["source_locale"]
    if source_locale is not None:
        _text(source_locale,"source locale",200)
        source_locale = canonical_locale(source_locale)

    order_values={field:(None if raw[field] is None else _integer(raw[field],field,MAX_ITEMS))
                  for field in ("category_order","row_order")}
    return MenuMuseItem(**values,**order_values,price_status=price_status,notes_original=notes,
                        notes_translation=localized_notes,source_locale=source_locale,dietary=tuple(diet),sources=refs)


def validate_muse_menu(request: MenuMuseRequest, payload: dict) -> MenuMuseResult:
    """Validate one result against trusted caller identity/source bytes metadata.

    A complete result is a model coverage claim, not proof of extraction
    accuracy or full menu coverage across unknown assets.
    """
    _bounded_payload(payload)
    fields=("schema_version","request","status","inspected_pages","unresolved","items")
    _fields(payload,fields,"menu result")
    if type(payload["schema_version"]) is not int or payload["schema_version"]!=SCHEMA_VERSION:
        raise ValueError("unsupported menu schema")
    if _json(payload["request"])!=_json(request.to_dict()):
        raise ValueError("response request/source hash mismatch")
    status=payload["status"]
    if status not in ("complete","partial"):
        raise ValueError("invalid menu coverage status")
    assets={a.asset_id:a for a in request.assets}
    inspected=_refs(payload["inspected_pages"],assets)
    inspected_set=set(inspected)
    required={SourceRef(a.asset_id,p) for a in request.assets for p in range(1,a.page_count+1)}
    unresolved=_strings(payload["unresolved"],"unresolved reason",MAX_ITEMS)
    raw_items=payload["items"]
    if type(raw_items) is not list or len(raw_items)>MAX_ITEMS:
        raise ValueError("invalid menu items")
    if status=="complete" and (inspected_set!=required or unresolved or not raw_items):
        raise ValueError("complete result requires all requested pages, items and no unresolved reasons")
    if status=="partial" and not unresolved:
        raise ValueError("partial result requires unresolved reasons")
    items={}
    for raw in raw_items:
        item=_item(raw,assets,inspected_set)
        if status=="complete" and (item.price_status=="uncertain" or any(d.state=="uncertain" for d in item.dietary)):
            raise ValueError("uncertain reading cannot be complete")
        # Deduplicate only fully equivalent readings; differences in variants,
        # categories, displayed prices, wording or notes remain distinct.
        key=_json({"reading":{k:v for k,v in item.to_dict().items() if k!="sources"},
                   "source_pages":sorted({(ref.asset_id,ref.page) for ref in item.sources})})
        if key in items:
            prior=items[key]
            item=MenuMuseItem(**{**prior.__dict__,"sources":tuple(sorted(set(prior.sources+item.sources),key=lambda r:(r.asset_id,r.page,r.tile_order or 0,r.tile_id or "")))})
        items[key]=item
    return MenuMuseResult(request,status,inspected,unresolved,tuple(items.values()))


class MenuMuseCache:
    """Content-addressed, per-restaurant local cache with bounded freshness.

    Uses an explicit trusted local directory, no network or raw image storage.
    Cache misses/corruption never produce an unverified menu.
    """
    def __init__(self, directory=None, ttl_seconds=DEFAULT_TTL_SECONDS, *, clock=time.time, enabled=None):
        if type(ttl_seconds) not in (int,float) or not math.isfinite(ttl_seconds) or not 0<ttl_seconds<=MAX_TTL_SECONDS:
            raise ValueError("invalid menu cache TTL")
        self.directory=Path(directory) if directory is not None else Path(os.environ.get("TABETAI_CACHE_DIR") or Path.home()/".cache"/"tabetai")/"menu-muse"
        self.ttl_seconds=ttl_seconds
        self.clock=clock
        self.enabled=enabled

    def _on(self):
        return os.environ.get("TABETAI_NO_CACHE")!="1" if self.enabled is None else self.enabled

    def path(self, request):
        return self.directory / request.restaurant_key / (request.key+".json")

    def _safe_path(self, request):
        return self._check_path(self.path(request))

    def _check_path(self,path):
        # The configured root is caller-trusted; no provider text enters a
        # path. A local symlink is not an acceptable cache subdirectory/file.
        if self.directory.is_symlink() or path.parent.is_symlink() or path.is_symlink():
            raise ValueError("unsafe menu cache path")
        return path

    def get(self, request: MenuMuseRequest) -> MenuMuseResult | None:
        raw=self._read_entry(self.path(request))
        try:
            return validate_muse_menu(request,raw) if raw is not None else None
        except (ValueError,TypeError,RecursionError):
            return None

    def _read_entry(self,path):
        if not self._on():
            return None
        try:
            path=self._check_path(path)
            fd=os.open(path,os.O_RDONLY|getattr(os,"O_NOFOLLOW",0)|getattr(os,"O_NONBLOCK",0))
            with os.fdopen(fd,"rb") as handle:
                info=os.fstat(handle.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_size>MAX_FILE_BYTES or info.st_mode&0o077:
                    return None
                data=json.loads(handle.read(MAX_FILE_BYTES+1),object_pairs_hook=_unique_object)
            _fields(data,("schema_version","stored_at","expires_at","result"),"cache entry")
            now=self.clock()
            if type(data["schema_version"]) is not int or data["schema_version"]!=SCHEMA_VERSION:
                return None
            stored,expires=data["stored_at"],data["expires_at"]
            if (type(stored) not in (int,float) or type(expires) not in (int,float)
                    or not all(map(math.isfinite,(stored,expires,now))) or stored>now
                    or not stored<expires or expires-stored>MAX_TTL_SECONDS
                    or now>=min(expires,stored+self.ttl_seconds)):
                return None
            return data["result"]
        except (OSError,ValueError,TypeError,RecursionError,OverflowError):
            return None

    def put(self, request: MenuMuseRequest, payload: dict) -> MenuMuseResult:
        result=validate_muse_menu(request,payload)
        # A fresh full reading is not downgraded by a later failed/partial
        # attempt on identical bytes; the attempt is returned as partial,
        # so the caller never mistakes this write for fresh full extraction.
        prior=self.get(request) if not result.complete else None
        if prior is None or not prior.complete:
            self._write_entry(self.path(request),result.to_dict())
        return result

    def _write_entry(self,path,value):
        if not self._on():
            return
        now=self.clock()
        if type(now) not in (int,float) or not math.isfinite(now):
            raise ValueError("invalid menu cache clock")
        entry={"schema_version":SCHEMA_VERSION,"stored_at":now,"expires_at":now+self.ttl_seconds,
               "result":value}
        _bounded_payload(entry)
        if len((json.dumps(entry,ensure_ascii=False,indent=2,allow_nan=False)+"\n").encode())>MAX_FILE_BYTES:
            raise ValueError("menu cache entry exceeds bound")
        path=self._check_path(path)
        # Use the repository's owner-only atomic writer. Directory hashes
        # avoid using source URLs, path traversal or restaurant names as paths.
        save(path,entry)

    def _image_descriptor_path(self, restaurant_id, scope):
        identity=sha256(_json(scope).encode()).hexdigest()
        restaurant_key=sha256(restaurant_id.encode()).hexdigest()
        return self.directory/restaurant_key/("image-"+identity+".json"),identity

    def get_image_descriptor(self,restaurant_id,scope):
        if not self._on():
            return None
        path,identity=self._image_descriptor_path(restaurant_id,scope)
        # A descriptor must be replaceable when a fresh response supersedes it.
        if not os.access(path.parent,os.W_OK):
            return None
        data=self._read_entry(path)
        if type(data) is dict and set(data)=={"identity","descriptor"} and data["identity"]==identity:
            return data["descriptor"]
        return None

    def put_image_descriptor(self,restaurant_id,scope,descriptor):
        path,identity=self._image_descriptor_path(restaurant_id,scope)
        self._write_entry(path,{"identity":identity,"descriptor":descriptor})

    def delete_image_descriptor(self,restaurant_id,scope):
        if self._on():
            path,_=self._image_descriptor_path(restaurant_id,scope)
            try:
                self._check_path(path).unlink(missing_ok=True)
            except (OSError,ValueError):
                # An unsafe/unavailable cache cannot block a fresh source read.
                pass

    def _page_request(self, request, asset_id, page):
        asset=next((a for a in request.assets if a.asset_id==asset_id),None)
        if asset is None:
            raise ValueError("unknown source asset")
        _integer(page,"source page",asset.page_count)
        # A per-page digest, if supplied, is computed by the trusted asset
        # preparer. Otherwise changing the parent file invalidates each page.
        content=(asset.page_sha256[page-1] if asset.page_sha256 else
                 sha256(f"{asset.sha256}:{page}".encode()).hexdigest())
        scope={"schema_version":SCHEMA_VERSION,"restaurant_id":request.restaurant_id,
               "source_provider":request.source_provider,"locale":"und",
               "extraction_version":request.extraction_version,"page_content":content}
        if asset.scope_sha256:
            scope["source_scope"]=asset.scope_sha256
        key=sha256(_json(scope).encode()).hexdigest()
        path=self.directory/request.restaurant_key/("page-"+key+".json")
        # Local virtual identity represents this single content-addressed page.
        # All original source attribution is restored to current trusted request
        # metadata on every read, never inherited from cached provider output.
        internal=MenuMuseRequest(request.restaurant_id,request.source_provider,"und",
                  request.extraction_version,(MenuAsset("content-page","https://cache.invalid/menu",content,1,scope_sha256=asset.scope_sha256),))
        return path,internal

    @staticmethod
    def _rewrite_page(payload,target_request,asset_id,page,*,keep_tiles=False):
        result={**payload,"request":target_request.to_dict(),
                "inspected_pages":[{"asset_id":asset_id,"page":page} for _ in payload["inspected_pages"]],
                "items":[{**i,"sources":[{**(s if keep_tiles else {}),"asset_id":asset_id,"page":page} for s in i["sources"]]}
                         for i in payload["items"]]}
        return result

    def put_page(self,request,asset_id,page,payload):
        """Cache a validated single-page portion of a consolidated request.

        Caller passes normal result JSON with status partial for a multi-page
        request. Page-layer cache accepts only a confidently covered page with
        no unresolved reasons. To pass a page-complete portion from batches,
        the payload may claim 'complete' only for this single page; it remains
        a partial consolidated result until every original page is assessed.
        """
        path,internal=self._page_request(request,asset_id,page)
        _fields(payload,("schema_version","request","status","inspected_pages","unresolved","items"),"page payload")
        if _json(payload["request"])!=_json(request.to_dict()):
            raise ValueError("page request mismatch")
        if payload["status"]!="complete" or payload["unresolved"]!=[]:
            raise ValueError("only complete single-page reading can be reused")
        assets={a.asset_id:a for a in request.assets}
        if _refs(payload["inspected_pages"],assets)!=(SourceRef(asset_id,page),):
            raise ValueError("page payload must cover exactly its requested page")
        if type(payload["items"]) is not list or len(payload["items"])>MAX_ITEMS:
            raise ValueError("invalid page items")
        for raw in payload["items"]:
            item=_item(raw,assets,{SourceRef(asset_id,page)})
            if item.price_status=="uncertain" or any(d.state=="uncertain" for d in item.dietary):
                raise ValueError("uncertain reading cannot be reused as complete")
        encoded=self._rewrite_page(payload,internal,"content-page",1)
        # Recognition is independent of display-language choice. Returned
        # translations must be produced/read via the dedicated text cache.
        encoded["items"]=[recognition_item(i) for i in encoded["items"]]
        result=validate_muse_menu(internal,encoded)
        self._write_entry(path,result.to_dict())
        return self.get_page(request,asset_id,page) if self._on() else self._rewrite_page(result.to_dict(),request,asset_id,page)

    def get_page(self,request,asset_id,page):
        """Return a page fragment with exact current source identity, or miss.

        The fragment's complete status applies to one inspected page only; run
        validate_muse_menu on the consolidated payload before final caching.
        """
        path,internal=self._page_request(request,asset_id,page)
        data=self._read_entry(path)
        if data is None:
            return None
        try:
            result=validate_muse_menu(internal,data)
            if not result.complete:
                return None
            return self._rewrite_page(result.to_dict(),request,asset_id,page)
        except (ValueError,TypeError,RecursionError):
            return None

    def _translation_path(self,request,original_fields,source_locale,target_locale,translation_version,*,context=None):
        if type(original_fields) is not dict or not 1<=len(original_fields)<=30:
            raise ValueError("invalid original textual fields")
        # Whitelisted textual fields only: prices, currency and OCR metadata
        # cannot accidentally invalidate otherwise identical translation.
        allowed=set(TRANSLATABLE_FIELDS)
        if not set(original_fields)<=allowed:
            raise ValueError("translation key accepts original textual fields only")
        normalized={}
        for key,value in original_fields.items():
            if key=="notes_original":
                normalized[key]=[unicodedata.normalize("NFC",s) for s in _strings(value,"note")]
            else:
                normalized[key]=None if value is None else unicodedata.normalize("NFC",_text(value,key))
        for locale in (source_locale,target_locale):
            if type(locale) is not str or not re.fullmatch(r"[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8}){0,3}",locale):
                raise ValueError("invalid translation locale")
        _text(translation_version,"translation version",200)
        identity={"schema_version":SCHEMA_VERSION,"restaurant_id":request.restaurant_id,
                  "source_provider":request.source_provider,
                  "source_locale":canonical_locale(source_locale),"target_locale":canonical_locale(target_locale),
                  "translation_version":translation_version,"original_fields":normalized}
        if context is not None:
            if type(context) is not dict or not set(context) <= {"provider","section","channel","menu","name","description","option_group","option","source_kind","option_collection","source_scope","menu_scope","service","schedule","menu_group","menu_book_order","variant_group","option_description","option_locale_policy"}:
                raise ValueError("invalid translation context")
            identity["context"] = {key: unicodedata.normalize("NFC", _text(value,key))
                                   for key,value in context.items() if value is not None}
        key=sha256(_json(identity).encode()).hexdigest()
        return self.directory/request.restaurant_key/("translation-"+key+".json"),identity

    def put_translation(self,request,original_fields,source_locale,target_locale,translation_version,translated_fields,*,context=None):
        path,identity=self._translation_path(request,original_fields,source_locale,target_locale,translation_version,context=context)
        _validate_translation_fields(identity["original_fields"],translated_fields)
        self._write_entry(path,{"identity":identity,"translated_fields":translated_fields})
        return translated_fields

    def get_translation(self,request,original_fields,source_locale,target_locale,translation_version,*,context=None):
        path,identity=self._translation_path(request,original_fields,source_locale,target_locale,translation_version,context=context)
        data=self._read_entry(path)
        try:
            if data is None or _json(data["identity"])!=_json(identity):
                return None
            _validate_translation_fields(identity["original_fields"],data["translated_fields"])
            return data["translated_fields"]
        except (KeyError,TypeError,ValueError):
            return None


def _validate_translation_fields(original,translated):
    if type(translated) is not dict or set(translated)!=set(original):
        raise ValueError("translation fields must match source fields")
    for field,value in translated.items():
        source=original[field]
        if field=="notes_original":
            if type(value) is not list or len(value)!=len(source):
                raise ValueError("translation notes must match source note count")
            for note in value: _text(note,"translated note")
        else:
            if (source is None)!=(value is None):
                raise ValueError("translation missing or fabricates textual field")
            _text(value,"translated field",nullable=True)
