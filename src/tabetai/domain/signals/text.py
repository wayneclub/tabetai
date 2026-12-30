"""Restaurant evidence for text."""
from tabetai.domain.labels import in_traditional


def _info_blob(info, course=None):
    info = info or {}
    texts = [in_traditional(info.get("cuisine"))]  # 해물 must warn of seafood as 海鮮 does
    texts += [info.get(k) for k in ("name", "cuisine", "view_text", "remarks", "seats",
             "hours", "access", "reservation_policy", "budget")]
    texts += [", ".join(label for label in info.get(key) or () if isinstance(label, str)) for key in ("categories", "genres")
              if isinstance(info.get(key), list)]  # "French, Seafood"
    for c in (info.get("courses") or []):
        texts += [c.get("name"), c.get("summary"), c.get("summary_original"), c.get("rule")]
    for m in (info.get("lunch_menu") or []) + (info.get("menu") or []):
        texts += [m.get("name"), m.get("desc")]
    if course:
        texts += [course.get("name"), course.get("summary"), course.get("rule")]
    for x in info.get("reviews_recent") or []:
        texts += [x.get("title"), x.get("excerpt")]
    return [t for t in texts if isinstance(t, str) and t]


def _word_hit(texts, words):
    for t in texts:
        low = t.lower()
        for w in words:
            if w.lower() in low:
                i = low.find(w.lower())
                return t[max(0, i-20):i+len(w)+20].strip()
    return None
