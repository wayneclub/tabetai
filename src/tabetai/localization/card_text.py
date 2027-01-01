"""Exact private card-text provenance. No menu/venue facts or source-language guesses."""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from hashlib import sha256
import json
import re
import unicodedata
from urllib.parse import urlsplit

from tabetai.localization.menu_translation import canonical_locale

POLICY = "card-text-v2"
CONTEXTS = frozenset(("venue_name","venue_area","venue_cuisine","venue_address","description",
                      "course","menu_item","review_title","review_dish","menu_link"))
_SCOPE = re.compile(r"[bu]:[0-9a-f]{64}")
_HASH = re.compile(r"[0-9a-f]{64}")
_RUN_SCOPE = re.compile(r"(?:u:)?[0-9a-f]{64}")
_CARD = ContextVar("card_translation_scope", default=(None,None))


def _digest(value):
    return sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode("utf-8")).hexdigest()


def text(value):
    return unicodedata.normalize("NFC",value.strip()) if isinstance(value,str) else ""


def branch_scope(row):
    """The exact provider branch, never a venue name, directory default or market alias."""
    if not isinstance(row,dict):
        return ""
    url=row.get("url")
    # The primary repository provider is Tabelog when the adapter omits
    # its name; keep the exact branch URL as independent identity.
    provider=row.get("provider") or "tabelog"
    try:
        parts=urlsplit(url) if isinstance(url,str) and len(url)<=2048 else None
        verified=bool(parts and parts.scheme=="https" and parts.hostname and parts.username is None
                      and parts.password is None and not parts.fragment and isinstance(provider,str)
                      and (parts.port is None or 0<parts.port<65536))
    except ValueError:
        verified=False
    if verified:
        return "b:"+_digest([provider,url])
    # Unknown branch may be given an ephemeral provider ID for this render,
    # never a durable identity based on the same visible shop name.
    identity=row.get("id") or row.get("place_id")
    if type(identity) in (str,int) and str(identity):
        return "u:"+_digest([str(provider),str(identity),str(url or "")])
    return ""


@contextmanager
def card_scope(row,info=None):
    token=_CARD.set((row,info))
    try:
        yield
    finally:
        _CARD.reset(token)


def _source_locale(value,item,origin,context):
    if not isinstance(item,dict):
        return "und"
    # A provider's declared original language only binds an observed
    # original field, not a display translation or the restaurant country.
    # Source locale binds the actual original field, not another field's label.
    if context=="description":
        original=item.get("description_original") or item.get("desc_original")
    else:
        original=item.get("name_original") if origin in ("menu","course","menu_link","review_mention") else item.get("title_original")
    if (original and text(original)!=text(value)) or item.get("translation_locale") and not original:
        return "und"
    if origin in ("menu","course","menu_link","review_title","review_mention"):
        return canonical_locale(item.get("source_locale"))
    return "und"


def _sense(row,info,item,origin):
    row=row if isinstance(row,dict) else {}
    info=info if isinstance(info,dict) else {}
    item=item if isinstance(item,dict) else {}
    values={"origin":origin,"provider":item.get("source_provider") or (
        info.get("menu_provider") if origin in ("menu","course","menu_link") else None) or row.get("provider") or "tabelog",
        "source_url":item.get("source_url") or (
        (info.get("menu_source_url") or info.get("menu_url") or info.get("official_menu_url"))
        if origin in ("menu","course","menu_link") else None) or row.get("url")}
    if origin in ("menu","course","menu_link","review_mention"):
        for key in ("source_item_id","source","menu","menu_group","menu_book_order","section","section_original",
                    "category","variant","variant_group","meal","channel","menu_scope","description_source",
                    "description_original","description","desc","summary","url"):
            if item.get(key) is not None:
                values[key]=item[key]
    if origin=="review_title":
        for key in ("id","source","date","excerpt","original_text"):
            if item.get(key) is not None:
                values[key]=item[key]
    if origin in ("menu","course","menu_link"):
        for key in ("menu_source","menu_provider","menu_url","official_menu_url","menu_channel","menu_scope"):
            if info.get(key) is not None:
                values["info_"+key]=info[key]
    # Bound the accepted data shape and hash the exact context, not price
    # or source text from other fields. Unsupported context stays ephemeral.
    valid=all(type(value) in (str,int,float) or value is None for value in values.values())
    if not valid:
        return ""
    try:
        if any(isinstance(value,str) and len(value)>8000 for value in values.values()):
            return ""
        return _digest({key:text(value) if isinstance(value,str) else value
                        for key,value in values.items() if value not in (None,"")})
    except (TypeError,ValueError,UnicodeError,OverflowError):
        return ""


@dataclass(frozen=True)
class TextRef:
    source: str
    context: str
    branch: str = ""
    scope: str = ""
    source_locale: str = "und"
    hint: tuple = field(default=(),compare=False,hash=False,repr=False)

    @property
    def renderable(self):
        return (self.context in CONTEXTS and _SCOPE.fullmatch(self.branch) is not None
                and _RUN_SCOPE.fullmatch(self.scope) is not None)

    @property
    def cacheable(self):
        return self.renderable and self.branch.startswith("b:") and _HASH.fullmatch(self.scope) is not None

    def payload(self):
        return {"source":self.source,"context":self.context,"branch_scope":self.branch,
                "source_scope":self.scope,"source_locale":self.source_locale}

    def identity(self,lang):
        return {**self.payload(),"target_locale":canonical_locale(lang),"policy":POLICY}

    def key(self,lang):
        return _digest(self.identity(lang))


def ref(source,context,*,row=None,info=None,item=None,origin=None):
    """One observed label; unscoped/unsupported identities stay run-local."""
    if row is None and info is None:
        row,info=_CARD.get()
    origin=origin or context
    branch=branch_scope(row)
    sources=[value for value in (row,info,item) if isinstance(value,dict)]
    no_store=any(value.get("no_store") is True or value.get("menu_no_store") is True for value in sources)
    row=row if isinstance(row,dict) else {}
    item=item if isinstance(item,dict) else {}
    hint=tuple((key,text(value)[:200]) for key,value in (
        ("venue",row.get("name")),("item",item.get("name")),("menu",item.get("menu")),
        ("section",item.get("section") or item.get("category")),("meal",item.get("meal")),
        ("description",item.get("description_original") or item.get("description") or item.get("desc")),
        ("review",item.get("excerpt"))) if text(value) and text(value)!=text(source))
    scope=_sense(row,info,item,origin) if branch else ""
    # A no-store source still needs its exact meaning boundary for the
    # current host answer. Prefix rather than erase the digest: it cannot
    # match a reusable cache entry or be written to the overlay.
    if scope and no_store:
        scope="u:"+scope
    return TextRef(text(source),str(context or ""),branch,scope,_source_locale(source,item,origin,context),hint)


def from_entry(entry):
    if not isinstance(entry,dict):
        return TextRef("","")
    source,context=entry.get("source"),entry.get("context")
    branch,scope=entry.get("branch_scope",""),entry.get("source_scope","")
    if not isinstance(branch,str) or branch and not _SCOPE.fullmatch(branch):
        branch=""
    if not isinstance(scope,str) or scope and not _RUN_SCOPE.fullmatch(scope):
        scope=""
    return TextRef(text(source),str(context or ""),branch,scope,canonical_locale(entry.get("source_locale")))


def as_ref(value):
    if isinstance(value,TextRef):
        return value
    source,context=value
    return ref(source,context)
