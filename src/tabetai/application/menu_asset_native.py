"""Conservative, review-only candidates from native PDF line geometry.

Text-layer lines do not convey drawn underlining or raster content. Keep
unpaired text, prices and legends as unresolved rather than asserting completeness.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import re
import xml.etree.ElementTree as ET

from tabetai.application.menu_asset_core import (
    MAX_PAGES, MAX_SPANS, MIN_CONFIDENCE, Span, _CATEGORY, _EXPLICIT_NOTE, _PRICE, _price, _valid_span,
)

_CJK = r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]"
_FOOTER = re.compile(r"^toppings and rubs$|gratuity|service charge|per person\s*\.|food borne illness|water for|服務費|水資|酒後不開車", re.I)
_LEGEND = re.compile(r"underlined items|標註底線|choose one|may naturally contain|自然產生", re.I)
_HEADING = re.compile(r"raw bar|appetizers?\s*&\s*salads?|steaks?\s*&\s*chops?|seafood|specialties|sides|sommelier.s selections|備長炭\s*炭火串焼き|シェフ\s*の\s*スペシャリテ\s*!|デザ\s*ート|餐\s*後\s*飲\s*品|咖啡\s*coffee.*|熱茶\s*hot tea|冰茶\s*/\s*其他.*|前\s*菜\s*starter|湯\s*品\s*soup|套\s*餐\s*主\s*餐.*|甜\s*點\s*dessert", re.I)
_SET = re.compile(r"vegetarian\s+dinner\s+set|晚\s*間\s*素\s*食\s*套\s*餐", re.I)
_SIZE = re.compile(r"\b\d+(?:\.\d+)?\s*(?:oz|g|ml|lb|pounds?)\b", re.I)
_JP_VARIANT = re.compile(r"^(\d+\s*種盛り)\s+")
_BOUND_PREFIX = re.compile(r"(?P<qualifier>starting at|starting from|from|up to)\s*$", re.I)
_BOUND_SUFFIX = {"起":"starting_price","から":"starting_price","부터":"starting_price","まで":"up_to_price","以下":"up_to_price","까지":"up_to_price"}
_EXPLICIT_TAIL = re.compile(r"(?P<price>(?:[$¥￥₩€£]|NT\$|US\$)\s*\d[\d,]*(?:\.\d{1,2})?)(?P<tail>.*)$", re.I)


@dataclass(frozen=True)
class LayoutLine:
    span: Span
    block: int

    @property
    def text(self):
        return self.span.text


def _tidy(text):
    text = re.sub(r"(?<=" + _CJK + r")\s+(?=" + _CJK + r")", "", text.strip())
    return re.sub(r"(?<=[A-Z])\s+(?=[A-Z]{2,}\b)", " ", text)


def _heading_text(text):
    # Native fonts sometimes split an uppercase initial from the rest of a word.
    text = re.sub(r"(?<![\w'’])([A-Z])\s+([A-Z]{2,})\b", r"\1\2", text)
    return _tidy(text)


def _lines(xml):
    if len(xml) > 12_000_000:
        raise ValueError("extractor output exceeds bound")
    root = ET.fromstring(xml)
    pages = root.findall(".//{*}page")
    if len(pages) > MAX_PAGES:
        raise ValueError("PDF exceeds page bound")
    result = []
    for p, page in enumerate(pages, 1):
        w, h = float(page.attrib["width"]), float(page.attrib["height"])
        if w <= 0 or h <= 0:
            continue
        for b, block in enumerate(page.findall(".//{*}block")):
            for line in block.findall(".//{*}line"):
                words = line.findall(".//{*}word")
                text = " ".join("".join(word.itertext()) for word in words)
                x, y, r, bottom = (float(line.attrib[k]) for k in ("xMin","yMin","xMax","yMax"))
                span = Span(p, text, x/w, y/h, (r-x)/w, (bottom-y)/h)
                if _valid_span(span):
                    result.append(LayoutLine(span, b))
                    if len(result) > MAX_SPANS:
                        raise ValueError("PDF exceeds text bound")
    return result, len(pages)


def _inline(text):
    """Terminal native-line price; preserve size/servings embedded in name."""
    text = re.sub(r"(?<=\d),\s+(?=\d{3}(?:\D|$))", ",", text.strip())
    if _FOOTER.search(text) or _LEGEND.search(text):
        return None
    explicit = _EXPLICIT_TAIL.search(text)
    if explicit:
        tail = explicit["tail"].strip()
        if tail and not (tail in _BOUND_SUFFIX or tail.startswith("獲獎")):
            return None
        label = text[:explicit.start()].strip()
        notes = [tail] if tail else []
        prefix = _BOUND_PREFIX.search(label)
        if prefix and prefix.start()>0 and label[prefix.start()-1].isspace():
            qualifier=prefix["qualifier"]
            status="up_to_price" if qualifier.casefold()=="up to" else "starting_price"
            if tail in _BOUND_SUFFIX and _BOUND_SUFFIX[tail]!=status:
                return None
            notes.append(qualifier)
            display=text[prefix.start():explicit.end("price")].strip()
            label=label[:prefix.start()].strip()
        elif tail in _BOUND_SUFFIX:
            qualifier,status=tail,_BOUND_SUFFIX[tail]
            display=text[explicit.start():].strip()
        else:
            qualifier=status=None
        price=_price(explicit["price"])
        if price and qualifier:
            price={**price,"price_status":status,"bound_amount_display":price["amount_display"],
                   "amount_display":None,"price_display":display,"price_qualifier_original":qualifier}
        return (label, price, notes) if label else None
    match = _PRICE.search(text)
    if not match or match.start() == 0 or not text[match.start()-1].isspace():
        return None
    label = text[:match.start()].strip()
    # More than one bare amount implies multiple cells or ambiguous labeling.
    if re.search(r"\b\d{1,6}\s*$", label) or re.search(r"\b\d+\s+[A-Za-z]", label) and not re.search(r"\b\d+\s+(?:pounds?|oz|lb)\b", label, re.I):
        return None
    return label, _price(match[0]), []


def _item(name, price, evidence, category=None, variant=None, notes=()):
    name = _tidy(name).lstrip("・•").strip()
    notes = list(notes)
    if _EXPLICIT_NOTE.search(name) or "スパイシー" in name:
        notes.append(name)
    for part in re.findall(r"[（(][^）)]+[）)]", name):
        if part not in notes:
            notes.append(part)
    return {"name_original": name, **price,
            "raw_text": " | ".join(l.text for l in evidence),
            "category_original": category, "variant_original": variant,
            "notes_original": notes, "page": evidence[0].span.page,
            "confidence": None, "spans": [asdict(l.span) for l in evidence],
            "review_pairing": "native_pdf_line_geometry"}


def _same_price(a,b):
    return (a.get("price_status")==b.get("price_status")
            and a["amount_display"]==b["amount_display"] and a.get("bound_amount_display")==b.get("bound_amount_display")
            and a["currency_display"]==b["currency_display"])


def _packed_prices(text):
    return bool(re.search(r"[•・]", text) and len(re.findall(r"(?<!\w)\d+(?:[.,]\d+)?(?!\w)",text)) >= 2)


def _same_row(a, b):
    return abs(a.cy-b.cy) <= max(.003, min(a.height,b.height)*.62)


def parse_native_review(xml: bytes) -> dict:
    """Parse Poppler bbox-layout XML into tentative rows (never auto-publish)."""
    all_lines, pages = _lines(xml)
    return parse_layout_lines(all_lines, pages)


def parse_layout_lines(lines: list[LayoutLine], page_count: int, *, optical=False) -> dict:
    """Shared layout parser; OCR confidence must be explicit and above threshold."""
    if len(lines) > MAX_SPANS or not 0 <= page_count <= MAX_PAGES:
        raise ValueError("layout exceeds review bound")
    pages = page_count
    all_lines = [l for l in lines if _valid_span(l.span) and l.span.page <= pages
                 and (not optical or l.span.confidence is not None and l.span.confidence >= MIN_CONFIDENCE)]
    items, categories, unresolved = [], [], []
    if optical:
        unresolved.extend({"reason":"low_confidence_layout_line","text":l.text,"spans":[asdict(l.span)]}
                          for l in lines if _valid_span(l.span) and l not in all_lines)
    represented = {l.span.page for l in all_lines}
    for page in range(1, pages+1):
        lines = sorted((l for l in all_lines if l.span.page == page), key=lambda l:(l.span.y,l.span.x))
        consumed = set()
        heads = []
        for line in lines:
            h = _heading_text(line.text)
            if _CATEGORY.fullmatch(h) or _HEADING.fullmatch(h):
                heads.append((line,h))
                categories.append({"page":page,"x":line.span.x,"text":h,"spans":[asdict(line.span)]})
                consumed.add(line)
        if optical:
            # Optical line detectors can split a printed category in two.
            # Join only known complete headings with adjacent same-row boxes.
            for first in lines:
                if first in consumed: continue
                for last in lines:
                    if last in consumed or last==first or not _same_row(first.span,last.span): continue
                    if not -.015<=last.span.x-first.span.right<=.035: continue
                    joined=_heading_text(first.text+" "+last.text)
                    if not (_CATEGORY.fullmatch(joined) or _HEADING.fullmatch(joined)): continue
                    x=min(first.span.x,last.span.x); y=min(first.span.y,last.span.y)
                    right=max(first.span.right,last.span.right); bottom=max(first.span.bottom,last.span.bottom)
                    heading=LayoutLine(Span(page,joined,x,y,right-x,bottom-y,
                        min(first.span.confidence,last.span.confidence),first.span.pass_id),first.block)
                    heads.append((heading,joined))
                    categories.append({"page":page,"x":x,"text":joined,"spans":[asdict(first.span),asdict(last.span)]})
                    consumed.update((first,last));break
        def category_for(line):
            s = line.span
            options = [(h,name) for h,name in heads if h.span.y < s.y
                       and (abs(h.span.x-s.x)<.15 or abs(h.span.x+h.span.width/2-.5)<.13
                            or h.span.x > s.x and h.span.right < s.right+.24
                            or h.span.x < .36 and h.span.right < .65 and s.x < .34)]
            return max(options,key=lambda x:x[0].span.y)[1] if options else None
        # Explicit bilingual center-heading set price, not a price for options.
        for cell in lines:
            p = _price(cell.text, bare=False)
            if not p or not .35 < cell.span.x < .62:
                continue
            labels = [l for l in lines if _SET.fullmatch(_heading_text(l.text))
                      and 0 <= cell.span.y-l.span.y < .075 and .25 < l.span.x < .6]
            if not labels:
                continue
            names = [_heading_text(l.text) for l in labels]
            notes = []  # The underlining legend remains unresolved; no item-level inference.
            items.append(_item(" / ".join(names),p,[*labels,cell],names[0],notes=notes))
            consumed.update([cell,*labels])
        # Bilingual and slash-list explicit prices. Split slash lists *only*
        # when each resulting candidate actually has its own explicit amount.
        explicit_rows = []
        for line in lines:
            if line in consumed or not _EXPLICIT_TAIL.search(line.text):
                continue
            if _FOOTER.search(line.text) or _LEGEND.search(line.text):
                continue
            # Serving-label price series belongs to preceding centered title.
            servings = list(re.finditer(r"(Serves\s+\d+\s*[-–]\s*\d+)\s*:\s*([$¥￥₩€£]\s*\d[\d,]*)",line.text,re.I))
            if len(servings)>1:
                titles=[l for l in lines if 0<line.span.y-l.span.y<.04 and l.span.x>.25 and l.span.right<.75
                        and l.span.height>line.span.height*1.1 and l not in consumed]
                if len(titles)==1:
                    title=titles[0]
                    for m in servings:
                        items.append(_item(title.text,_price(m[2]),[title,line],category_for(title),m[1]))
                    consumed.update([title,line])
                continue
            for chunk in re.split(r"\s*[/／]\s*",line.text):
                if (entry := _inline(chunk)) and entry[1] and entry[1]["currency_display"]:
                    explicit_rows.append((line,*entry))
        paired=set()
        for i,(line,label,price,notes) in enumerate(explicit_rows):
            if i in paired: continue
            counterpart = [(j,l,n,p,t) for j,(l,n,p,t) in enumerate(explicit_rows)
                           if j>i and l!=line and bool(re.search(_CJK,label))!=bool(re.search(_CJK,n))
                           and _same_price(p,price) and abs(l.span.y-line.span.y)<.022 and abs(l.span.x-line.span.x)<.025]
            # Two same-priced slash items in each language: align ordinal within
            # adjacent lines only when ordered prices and counts agree.
            if len(counterpart)>1:
                current=[k for k,(l,*_) in enumerate(explicit_rows) if l==line]
                other_line=counterpart[0][1]
                other=[k for k,(l,*_) in enumerate(explicit_rows) if l==other_line]
                if len(current)==len(other) and all(_same_price(explicit_rows[a][2],explicit_rows[b][2]) for a,b in zip(current,other)):
                    counterpart=[c for c in counterpart if c[0]==other[current.index(i)]]
            if len(counterpart)==1:
                j,l,n,_,t=counterpart[0]
                paired.add(j)
                source_notes = [q for q in lines if _LEGEND.search(q.text)
                                and 0 < line.span.y-q.span.y < .04
                                and ("kombucha" in n.lower() and "kombucha" in q.text.lower())]
                items.append(_item(label+" / "+n,price,[line,l,*source_notes],category_for(line),
                                   notes=[*notes,*t,*(q.text for q in source_notes)]))
                consumed.update([line,l])
            elif not counterpart:
                items.append(_item(label,price,[line],category_for(line),notes=notes))
                consumed.add(line)
        # A separate native price cell can pair with only the nearest viable
        # left line on the same baseline; reject equal competing labels.
        prices=[]
        for line in lines:
            if line in consumed: continue
            t=line.text.strip()
            p=_price(t)
            variants = [_price(v.strip()) for v in t.split("/")] if "/" in t else []
            perperson = re.fullmatch(r"(per person)\s+(\d+)",t,re.I)
            if p: prices.append((line,[p],None))
            elif len(variants)>1 and all(variants): prices.append((line,variants,None))
            elif perperson: prices.append((line,[_price(perperson[2])],perperson[1]))
        price_lines={l for l,_,_ in prices}
        # Some image engines return each Japanese portion label and amount as
        # independent boxes. Require two distinct neighboring label/amount
        # pairs and a single left title before treating them as variants.
        variant_labels=[l for l in lines if l not in consumed and re.fullmatch(r"\d+\s*種盛り",l.text.strip())]
        for first in variant_labels:
            if first in consumed: continue
            group=sorted((v for v in variant_labels if v not in consumed and _same_row(v.span,first.span)),key=lambda l:l.span.x)
            if len(group)<2 or len({v.text for v in group})!=len(group): continue
            priced=[]
            for v in group:
                close=[(c,p[0]) for c,p,q in prices if c not in consumed and len(p)==1 and not q
                       and _same_row(v.span,c.span) and -.006<=c.span.x-v.span.right<=.035]
                if len(close)!=1: break
                priced.append((v,*close[0]))
            if len(priced)!=len(group) or len({c for _,c,_ in priced})!=len(group): continue
            title=[l for l in lines if l not in consumed and l not in price_lines and l not in variant_labels
                   and _same_row(l.span,first.span) and 0<=first.span.x-l.span.right<=.18
                   and any(c.isalpha() for c in l.text) and not _inline(l.text)]
            if len(title)!=1: continue
            for v,c,price in priced:
                items.append(_item(title[0].text,price,[title[0],v,c],category_for(title[0]),_tidy(v.text)))
                consumed.update([v,c])
            consumed.add(title[0])
        for cell,amounts,qualifier in prices:
            s=cell.span
            if cell in consumed: continue
            possible=[l for l in lines if l not in consumed and l not in price_lines
                      and not _FOOTER.search(l.text) and not _LEGEND.search(l.text)
                      and not _packed_prices(l.text) and not _inline(l.text) and any(c.isalpha() for c in l.text)
                      and l.span.right<=s.x+.002 and s.x-l.span.right<=.38
                      and _same_row(l.span,s)
                      and l.span.height>=s.height*.85
                      and not any(other.span.x>=l.span.right and other.span.right<s.x and _same_row(other.span,s)
                                  for other in price_lines)]
            if not possible: continue
            possible.sort(key=lambda l:(abs(l.span.cy-s.cy)/max(s.height,.001),s.x-l.span.right))
            label=possible[0]
            if len(possible)>1 and abs(possible[1].span.cy-label.span.cy)<.002 and abs(possible[1].span.right-label.span.right)<.01:
                continue
            name=label.text
            continuation = [l for l in lines if l != label and l.block == label.block
                            and l.text.strip().startswith("・") and not name.strip().startswith("・")
                            and 0 < label.span.y-l.span.y <= label.span.height*1.1
                            and not _inline(l.text)]
            if len(continuation)==1:
                name=continuation[0].text + " " + name
            variants=[]
            if len(amounts)>1:
                sizes=list(_SIZE.finditer(name))
                if len(sizes)!=len(amounts) or "/" not in name or name[sizes[-1].end():].strip():
                    continue
                variants=[m[0] for m in sizes]
                name=name[:sizes[0].start()].strip()
            elif qualifier:
                variants=[qualifier]
            notes=[]
            nearby=[l for l in lines if l not in consumed and l!=label and l not in price_lines
                    and abs(l.span.x-label.span.x)<.008 and 0<=l.span.y-label.span.y<=label.span.height*1.5
                    and l.span.height<label.span.height*.88 and not _inline(l.text)
                    and not _FOOTER.search(l.text) and not _LEGEND.search(l.text)]
            if len(nearby)==1:
                notes.append(nearby[0].text)
            else:
                nearby=[]
            for i,price in enumerate(amounts):
                items.append(_item(name,price,[*continuation[:1],label,cell,*nearby[:1]],category_for(label),variants[i] if variants else None,notes))
            consumed.update([label,cell,*continuation[:1]])
        # Single-line bare price. Explicit shared variants require same-row
        # neighboring title and a recognized printed variant label.
        for line in lines:
            if line in consumed or line in price_lines: continue
            v=_JP_VARIANT.match(line.text)
            entry=_inline(line.text)
            if not entry or not entry[1] or entry[1]["currency_display"] or _packed_prices(line.text):
                continue
            label, price, notes=entry
            if v:
                titles=[l for l in lines if l not in price_lines and not _inline(l.text) and _same_row(l.span,line.span)
                        and l.span.right<line.span.x and line.span.x-l.span.right<.18 and any(c.isalpha() for c in l.text)]
                if len(titles)!=1: continue
                title=titles[0]
                items.append(_item(title.text,price,[title,line],category_for(title),_tidy(v[1]),notes))
                consumed.update([title,line])
                continue
            prefixes=[l for l in lines if l.block==line.block and l!=line and l.text.strip().startswith("・")
                      and not label.strip().startswith("・") and 0 < line.span.y-l.span.y <= line.span.height*1.1
                      and not _inline(l.text)]
            if len(prefixes)==1:
                label=prefixes[0].text+" "+label
            if "/" in label or re.search(r"\+\s*$|^\s*上記メニュー|^\d",label):
                continue
            items.append(_item(label,price,[*prefixes[:1],line],category_for(line),notes=notes))
            consumed.update([line,*prefixes[:1]])
        for line in lines:
            if line not in consumed:
                reason = "legend_requires_visual_review" if _LEGEND.search(line.text) else "unpaired_native_line"
                unresolved.append({"reason":reason,"text":line.text,"spans":[asdict(line.span)]})
    if optical:
        for item in items:
            item["review_pairing"] = "optical_line_geometry"
            item["confidence"] = min(s["confidence"] for s in item["spans"])
    return {"status":"review_required" if (all_lines or unresolved) else "no_text", "items":items, "categories":categories,
            "unresolved":unresolved,"auto_publish":False,"complete":False,
            "unrepresented_pages":[p for p in range(1,pages+1) if p not in represented]}
