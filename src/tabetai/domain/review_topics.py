"""Conservative, source-local observations from already received review text.

This is not a sentiment model or a rating. Only explicit phrases are classified;
ambiguous phrasing, missing text and unavailable sources never become complaints.
No text, identities or fingerprints survive the aggregation.
"""
import re
import unicodedata

from tabetai.domain.platforms import MAP_SOURCE, PLATFORMS, facts
from tabetai.domain.review_distribution import _lower
from tabetai.domain.venue import identity_conflict

MIN_SAMPLE = 10
MIN_MENTIONS = 3
MIN_LOWER = .10

# Each row contains literal, scoped praise/complaint patterns. Do not infer a
# positive merely from an aspect noun (e.g. "service speed", "birthday").
# Chinese pairs support both scripts. Japanese and Korean retain their suffixes;
# Latin patterns use boundaries. Different-language patterns may occur together.
_RULES = {
    "freshness": (
        r"\b(?:fresh (?:fish|seafood|ingredients)|(?:fish|seafood|ingredients) (?:was|were|is|are) (?:very )?fresh)\b|新[鮮鲜]な(?:魚|食材)|(?:魚|食材)(?:も|が|は|很|都很|非常|相當|相当|真)?新[鮮鲜]|신선(?:한|해요|했어요|합니다)|\b(?:pescado|marisco|ingredientes?) fresc[oa]s?\b",
        r"\b(?:not fresh|stale (?:fish|seafood|ingredients))\b|不新[鮮鲜]|(?:(?:魚|食材)(?:も|が|は)?)?新鮮(?:では|じゃ)(?:ない|なかった)|신선하지 (?:않|못)|\b(?:no (?:estaba|estaban|era|eran) fresc[oa]s?|(?:pescado|marisco) pasado)\b",
    ),
    "taste": (
        r"\b(?:delicious|tasty|excellent food)\b|好[吃喫]|美味しい|美味しかった|(?:味道|餐點|餐点|料理)美味|맛있(?:다|어요|었|고|는|음)|맛나(?:요|고)|\b(?:delicios[oa]s?|sabros[oa]s?|comida excelente)\b",
        r"\b(?:bland|tasteless|bad food|not (?:very )?(?:delicious|tasty))\b|不好吃|[難难]吃|[没沒][有]?味道|美味し(?:くない|くなかった)|맛없|맛있지 않|\b(?:ins[ií]pid[oa]s?|sin sabor|comida mala)\b",
    ),
    "service": (
        r"\b(?:friendly (?:staff|service|servers?)|(?:staff|servers?) (?:was|were|are) (?:very )?friendly|(?:great|attentive) service)\b|(?:服務|服务|店員|店员|員工|员工|態度|态度)(?:人員|人员|都|很|非常|十分|也|好|的)*?(?:[親亲]切|[熱热]情|[週周]到)|(?:接客|店員|スタッフ)(?:が|は|も)?(?:とても)?(?:丁寧|親切)|친절(?:해요|했어요|합니다|하네요|하고|한|했)|\b(?:servicio amable|personal amable|trato amable|atenci[oó]n excelente)\b",
        r"\b(?:rude (?:staff|service|servers?)|(?:staff|servers?) (?:was|were|are) rude|(?:bad|poor) service|not (?:very )?friendly)\b|(?:服務|服务|店員|店员|態度|态度)(?:很|也|非常|真的)?(?:差|[惡恶]劣|冷淡|不[親亲]切|不[熱热]情|不[週周]到)|接客(?:が|は)?(?:悪い|悪かった|雑)|不親切|불친절|안 친절|친절하지 않|\b(?:mal servicio|servicio malo|personal grosero|trato desagradable|no (?:fue|eran?) amables?)\b",
    ),
    "speed": (
        r"\b(?:fast|quick|prompt) service\b|(?:上菜|出餐|服務速度|服务速度)(?:很|非常|也|真的)?快|料理(?:の提供|提供)?が早(?:い|かった)|(?:빨리|빠르게) 나(?:와|왔|오)|\b(?:servicio (?:fue |era |es )?r[aá]pido|comida lleg[oó] r[aá]pido)\b",
        r"\b(?:slow service|service (?:was|is) (?:very )?slow|waited (?:over |more than )?(?:an hour|[3-9]\d minutes) for (?:our |the )?food)\b|(?:上菜|出餐|服務速度|服务速度)(?:很|非常|也|真的)?慢|料理(?:の提供|提供)?が遅(?:い|かった)|(?:음식|요리)(?:이|가)? 늦게 나|\b(?:servicio (?:fue |era |es )?lento|comida tard[oó] mucho)\b",
    ),
    "noise": (
        r"\b(?:quiet (?:room|place|restaurant|atmosphere)|(?:room|restaurant|atmosphere) (?:was|is) quiet|peaceful atmosphere)\b|(?:[環环]境|空間|空间|店[內内]|[氣气]氛)(?:很|非常|也|真的)?(?:安[靜静]|[寧宁][靜静])|静かな(?:店|空間|雰囲気)|(?:店内|雰囲気)(?:が|は)?静か|조용(?:하고|한|했어요|해요)|\b(?:sala|lugar|ambiente) tranquil[oa]\b",
        r"\b(?:noisy (?:room|place|restaurant)|(?:room|table|restaurant) (?:was|is) (?:very )?(?:loud|noisy)|not (?:very )?quiet|too noisy)\b|(?:[環环]境|空間|空间|店[內内])(?:太|很|非常|真的|不)?(?:吵|[嘈吵][雜杂])|不安[靜静]|うるさ(?:い|かった)|静か(?:では|じゃ)(?:ない|なかった)|시끄러(?:워|웠|운)|조용하지 않|\b(?:demasiado ruido|muy ruidos[oa]|ambiente ruidoso|no (?:era|estaba) tranquil[oa])\b",
    ),
    "cleanliness": (
        r"\b(?:clean (?:restaurant|tables?|room)|(?:tables?|restaurant|room) (?:was|were|is|are) clean)\b|(?:[環环]境|桌面|餐桌|店[內内]|[廁厕]所)(?:都|很|非常|十分)?[乾干][淨净]|(?:店内|席)(?:が|は)?清潔|清潔な店|(?:매장|테이블)(?:이|가)? (?:정말 )?(?:깨끗|깔끔)|\b(?:restaurante limpio|mesas limpias|sala limpia)\b",
        r"\b(?:dirty (?:tables?|restaurant|room)|(?:tables?|restaurant|room) (?:was|were|is|are) dirty|not (?:very )?clean|isn't clean)\b|不[乾干]淨|不[乾干][净淨]|(?:桌面|餐桌|店[內内])(?:很|太)?[髒脏]|不衛生|清潔(?:では|じゃ)(?:ない|なかった)|더러(?:워|웠|운)|깨끗하지 않|\b(?:mesas sucias|restaurante sucio|no (?:estaba|estaban) limpi[oa]s?)\b",
    ),
    "value": (
        r"\b(?:good value|great value|reasonably priced)\b|[性]?[價价]比(?:很|非常)?高|(?:cp值|性[價价]比)(?:很|非常)?好|[價价]格合理|很[劃划]算|コスパ(?:が|は)?(?:良い|よい|最高)|가성비(?:가|도)? ?(?:좋|최고)|\b(?:buena relaci[oó]n calidad[ -]precio|precio razonable)\b",
        r"\b(?:overpriced|poor value|too expensive)\b|[價价]格(?:偏高|太[貴贵])|不[劃划]算|(?:cp值|性[價价]比)(?:很)?低|コスパ(?:が|は)?(?:悪い|悪かった)|가성비(?:가|도)? ?(?:나쁘|별로)|너무 비싸|\b(?:precio excesivo|demasiado car[oa]|mala relaci[oó]n calidad[ -]precio)\b",
    ),
    "wait": (
        r"\b(?:no wait|short wait|seated immediately)\b|不用排[隊队]|[無无]需等候|等候[時間]{2}很短|待ち時間なし|すぐ(?:に)?入店|대기 없이|웨이팅 없이|\b(?:sin espera|espera breve)\b",
        r"\b(?:long wait|long queue|waited (?:over |more than )?(?:an hour|[3-9]\d minutes) for (?:a |our |the )?table)\b|(?:排[隊队]|等候)(?:[時間时]{2})?(?:很|太|非常)?[長长]|排[隊队]很久|排队很久|待ち時間が長|長い行列|(?:웨이팅|대기)(?:이|가)? (?:너무 |정말 )?길|\b(?:larga espera|cola larga|espera muy larga)\b",
    ),
    "portion": (
        r"\b(?:generous|large) portions?\b|[份分]量(?:很|也很|都很)?足|份量充足|量が多(?:い|かった)|ボリューム満点|양(?:이|도)? 많|푸짐(?:해|했|한)|\b(?:porciones|raciones) (?:generosas|grandes)\b",
        r"\b(?:small|tiny) portions?\b|[份分]量(?:偏少|太少|很少|不足)|量が少(?:ない|なかった)|양(?:이|도)? 적|\b(?:porciones|raciones) peque[nñ]as\b",
    ),
}

_COMPILED = re.compile("|".join(
    f"(?P<{key}_{polarity}>{pattern})"
    for key, pair in _RULES.items()
    for polarity, pattern in zip(("negative", "positive"), reversed(pair))
), re.I)
# Skip quoted or attributed opinions, conditional intent and hedges. Clause
# boundaries prevent a complaint in one part overriding praise of another.
_QUOTES = re.compile(r'“[^”]*”|‘[^’]*’|「[^」]*」|『[^』]*』|«[^»]*»|"[^"]*"|(?<!\w)\x27[^\x27]+\x27(?!\w)')
_UNCERTAIN = re.compile(
    r"\b(?:reviews? (?:say|said|mention)|(?:other |someone )?people (?:say|said)|heard that|so.called|supposed to be|"
    r"if only|hopefully|wish(?:ed)?|supposedly|apparently|according to|"
    r"dicen que|seg[uú]n reseñas|ojal[aá]|si fuera)\b|"
    r"聽說|听说|據說|据说|評論(?:說|说)|评论(?:說|说)|希望|如果|但願|但愿|口コミ(?:で|には)|"
    r"と聞いた|と書いて|らしい|だったら|좋겠|라고 들었|리뷰에서", re.I)
_SPLIT = re.compile(r"[\n。！？!?；;,.，]+|\b(?:but|however|though|although|pero|aunque|sin embargo)\b|但是|不過|不过|然而|可是|けれど|しかし|하지만|그런데", re.I)
# If a positive phrase has local negation that isn't an explicitly supported
# complaint, abstain. Do not spill negation across a contrast delimiter or infer
# that merely denying a negative is praise.
_BEFORE = re.compile(r"(?:\b(?:not|never|no|neither|without|sin|ni)\b|n['’]t\b|不|沒|没|無|无|未|안 |못 )[^\n。！？!?；;,.，]{0,13}$", re.I)
_AFTER = re.compile(r"^(?:\s*(?:では|じゃ)?(?:ない|なかった)|く(?:ない|なかった)|지\s*(?:않|못))")
_DENIED_NEGATIVE = re.compile(r"(?:\b(?:not|never|no|without|sin|ni)\b|n['’]t\b)(?:\s+(?:a|the|very|really|era|estaba|una|un)){0,2}\s*$|(?:不是|並非|并非|不|沒|没|無|无|안 )\s*$", re.I)


def classify(text):
    """Return only observed polarity per topic; no rating-to-sentiment inference."""
    if not isinstance(text, str):
        return {}
    seen = {}
    for clause in _SPLIT.split(_QUOTES.sub(" ", unicodedata.normalize("NFKC", text).casefold())):
        if not clause or _UNCERTAIN.search(clause):
            continue
        for match in _COMPILED.finditer(clause):
            topic, polarity = match.lastgroup.rsplit("_", 1)
            before = clause[max(0, match.start()-25):match.start()]
            after = clause[match.end():match.end()+12]
            denial = _BEFORE if polarity == "positive" else _DENIED_NEGATIVE
            if denial.search(before) or _AFTER.search(after):
                continue
            seen.setdefault(topic, set()).add(polarity)
    return {key: "mixed" if len(signs) > 1 else next(iter(signs)) for key, signs in seen.items()}


def _text(item):
    original = item.get("original_text")
    if isinstance(original, str) and original.strip():
        return original.strip(), 2
    if item.get("translated") or item.get("translated_only") or item.get("is_translated"):
        return "", 0
    body = item.get("excerpt") or item.get("text") or item.get("title") or ""
    return (body.strip(), 1) if isinstance(body, str) else ("", 0)


def _fingerprint(text):
    return "".join(c for c in unicodedata.normalize("NFKC", text).casefold() if c.isalnum())


def summarize(source, records):
    """Count at most one observation per native ID or exact normalized text.

    Native IDs win over revised/translated views of the same review. If IDs are
    absent, exact normalized body text is a conservative source-local fallback
    (identical independent texts may collapse). Input is the fetched review list,
    *not* display snippets. Never sum multiple providers' denominators.
    """
    if not isinstance(source, str) or source not in PLATFORMS or source == MAP_SOURCE or not facts(source).mine_reviews:
        return None
    selected = {}
    total = 0
    for item in records:
        if not isinstance(item, dict) or item.get("source") not in (None, source):
            continue
        total += 1
        body, quality = _text(item)
        plain = _fingerprint(body)
        if not plain:
            continue
        ident = item.get("review_id") or item.get("id")
        native = type(ident) in (str, int) and bool(ident)
        key = ("id", str(ident)) if native else ("text", plain)
        title = item.get("title")
        # The native original body is sufficient; a separately translated title
        # (or repeated title/body line) cannot add another review to the count.
        if quality == 2 or not isinstance(title, str):
            title = ""
        priority = (quality, len(body))
        if key not in selected or priority > selected[key][0]:
            selected[key] = (priority, plain, title, body)
    if not selected:
        return None
    unique = set()
    topics = {}
    matched = 0
    for _, plain, title, body in selected.values():
        if plain in unique:
            continue
        unique.add(plain)
        observed = classify(title + "\n" + body)
        matched += bool(observed)
        for topic, polarity in observed.items():
            counts = topics.setdefault(topic, dict(positive=0, negative=0, mixed=0))
            counts[polarity] += 1
    n = len(unique)
    return dict(source=source, sample_size=n, received=total, matched=matched,
                basis="deduplicated_text_sample", topics=topics)


def matches_venue(source, listing, detail):
    """Use the branch already established by the reader, never a conflicting
    identity or rating feed. Other catalogs' reviews require their own matched
    listing, not the leading listing's ID.
    """
    if (any(entry.get("provider") not in (None, source) or entry.get("rating_source") not in (None, source)
            for entry in (listing, detail)) or identity_conflict(listing, detail)):
        return False
    for key in ("provider_id", "id"):
        if listing.get(key) and detail.get(key) and str(listing[key]) != str(detail[key]):
            return False
    return True


def for_venue(source, listing, detail, records):
    return summarize(source, records) if matches_venue(source, listing, detail) else None


def strong_topics(evidence, *, per_polarity=2):
    """Independent caps keep a credible complaint from disappearing behind praise."""
    rows = {"positive": [], "negative": []}
    for sample in evidence or ():
        if not isinstance(sample, dict) or sample.get("basis") != "deduplicated_text_sample":
            continue
        source, n, topics = sample.get("source"), sample.get("sample_size"), sample.get("topics")
        if (not isinstance(source, str) or source not in PLATFORMS or source == MAP_SOURCE or not facts(source).mine_reviews
                or type(n) is not int or n < MIN_SAMPLE or not isinstance(topics, dict)):
            continue
        for topic, counts in topics.items():
            if topic not in _RULES or not isinstance(counts, dict):
                continue
            totals = [counts.get(sign) for sign in ("positive", "negative", "mixed")]
            if any(type(value) is not int or value < 0 for value in totals) or sum(totals) > n:
                continue
            for sign, found in rows.items():
                k = counts[sign]
                if k >= MIN_MENTIONS and (lower := _lower(k, n)) >= MIN_LOWER:
                    found.append((lower, k, topic, sample["source"], n))
    out = []
    for sign, found in rows.items():
        seen = set()
        for _, k, topic, source, n in sorted(found, reverse=True):
            if topic in seen:
                continue
            out.append(dict(topic=topic, polarity=sign, source=source, count=k, sample_size=n))
            seen.add(topic)
            if len(seen) >= per_polarity:
                break
    return out
