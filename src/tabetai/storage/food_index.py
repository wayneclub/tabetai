"""In-memory alias, lexical and relation indexes over one validated corpus.

The index is a disposable derivative: it is rebuilt per process and never
edited. Quarantined, retired and superseded claims are not reachable.
"""
from collections import defaultdict
import hashlib
import math
import os
from pathlib import Path
import re
import unicodedata

from tabetai.storage.food_knowledge import canonical, load_corpus, validate_corpus

PACKAGED = Path(__file__).resolve().parents[1] / "knowledge/corpus"
CJK = re.compile(r"[぀-ヿ㐀-鿿가-힯]+")


class CorpusError(ValueError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def normalize(text):
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", text).casefold()).strip()


# Japanese, Taiwanese and older forms of one character, each pair ending in the form compared.
_FORMS = str.maketrans(dict((
    "焼燒 鶏雞 鷄雞 塩鹽 麺麵 麪麵 巻卷 黒黑 団團 鉄鐵 桜櫻 緑綠 醸釀 楽樂 鯵鰺 雑雜 沢澤 専專 広廣 醤醬 懐懷 薬藥 "
    "竜龍 産產 氷冰 実實 弁便 浜濱 縄繩 円圓 糸絲 変變 歯齒 様樣 殻殼 髪髮 児兒 蔵藏 発發 篭籠 仏佛 徳德 蛍螢 滝瀧 "
    "栄榮 処處 芸藝 坦擔 担擔 臺台 温溫 国國 亀龜 豊豐 満滿 炉爐 黄黃 点點 条條 寿壽 伝傳 関關 恵惠 呉吳 抜拔 裏裡 横橫 戸戶"
).split()))


_JAPANESE = {ord(new): old for old, new in ((chr(a), b) for a, b in reversed(_FORMS.items())) if old not in "弁坦臺鷄麪糸"}


def japanese_form(text):
    """The Japanese form of each character: 鹿兒島 is 鹿児島."""
    return normalize(text).translate(_JAPANESE)


def fold(text):
    """`normalize`, with one form for each character: 担々麺 and 擔擔麵 are the same name."""
    return re.sub("(.)々", r"\1\1", normalize(text)).translate(_FORMS)


def tokens(text):
    """Words for alphabetic scripts, character bigrams for CJK."""
    text, found = normalize(text), set()
    for run in CJK.findall(text):
        found.update({run} if len(run) < 2 else {run[i:i + 2] for i in range(len(run) - 1)})
    found.update(re.findall(r"[a-z0-9]{2,}", CJK.sub(" ", text)))
    return found


def relation(claim):
    """Original relation name for legacy edges, predicate for authored claims."""
    if claim["predicate"] == "legacy_relation":
        return claim["legacy"]["original_relation"]
    return claim["predicate"]


class FoodIndex:
    def __init__(self, manifest, records):
        self.manifest = manifest
        self.release = manifest["release"]
        self.status = manifest["status"]
        self.digest = hashlib.sha256(canonical(manifest).encode()).hexdigest()
        self.entities = {r["id"]: r for r in records.get("entity", [])
                         if r["review_status"] not in {"quarantined", "retired"}}
        self.sources = {r["id"]: r for r in records.get("source", [])}
        usable = [r for r in records.get("claim", [])
                  if r["review_status"] not in {"quarantined", "retired"}
                  and r["subject"] in self.entities]
        replaced = {old for r in usable if r["review_status"] == "reviewed" for old in r["supersedes"]}
        self.claims = {r["id"]: r for r in usable if r["id"] not in replaced}
        self.withheld_claims = len(records.get("claim", [])) - len(self.claims)
        self.explanations = [r for r in records.get("explanation", [])
                             if r["review_status"] not in {"quarantined", "retired"}]
        # Held-out judgments must never be reachable from runtime retrieval.
        self.cases = [r for r in records.get("case", []) if r["split"] == "authoring"]
        self.by_subject, self.by_object = defaultdict(list), defaultdict(list)
        for claim in sorted(self.claims.values(), key=lambda c: c["id"]):
            self.by_subject[claim["subject"]].append(claim)
            if claim["value"]["kind"] == "entity_ref":
                self.by_object[claim["value"]["entity_id"]].append(claim)
        self.names = defaultdict(list)
        self.postings = defaultdict(dict)
        for key, entity in sorted(self.entities.items()):
            for lang, name in self.entity_names(key):
                self.names[normalize(name)].append({"id": key, "language": lang, "name": name})
                for token in tokens(name):
                    self.postings[token][key] = 1.0
        for unit in self.explanations:
            found = tokens(" ".join(unit["sections"].values()))
            for key in unit["entity_ids"]:
                for token in found if key in self.entities else ():
                    self.postings[token].setdefault(key, 0.3)

    @classmethod
    def open(cls, directory=None, *, as_of, allow_draft=False):
        root = Path(directory) if directory else PACKAGED
        if not (root / "manifest.json").is_file():
            raise CorpusError("corpus_missing", "No food corpus is installed at the requested location")
        try:
            manifest, records = load_corpus(root)
            report = validate_corpus(root, as_of=as_of)
        except (ValueError, OSError, KeyError, TypeError) as error:
            raise CorpusError("corpus_incompatible", str(error)[:300]) from error
        if not report["valid"]:
            raise CorpusError("corpus_incompatible", canonical(report["errors"][:3])[:300])
        if manifest["status"] != "published" and not allow_draft:
            raise CorpusError("corpus_not_published",
                              "Draft knowledge needs an explicit --allow-draft and stays unverified")
        return cls(manifest, records)

    def entity_names(self, key):
        entity = self.entities[key]
        for lang, name in entity["labels"].items():
            if name:
                yield lang, name
        for lang, names in entity["aliases"].items():
            for name in names:
                if name != entity["labels"].get(lang):
                    yield lang, name

    def resolve(self, term):
        """Every entity sharing a name; ambiguity is returned, never settled."""
        found, seen = [], set()
        for row in self.names.get(normalize(term), []):
            if row["id"] not in seen:
                seen.add(row["id"])
                entity = self.entities[row["id"]]
                found.append({"id": row["id"], "kind": entity["kind"], "matched_name": row["name"],
                              "matched_language": row["language"], "labels": entity["labels"]})
        return found

    def lexical(self, terms, limit=40):
        scores = defaultdict(float)
        total = max(1, len(self.entities))
        for term in terms:
            wanted = tokens(term)
            for token in wanted:
                rows = self.postings.get(token, {})
                for key, weight in rows.items():
                    scores[key] += weight * math.log(1 + total / len(rows)) / len(wanted)
        return sorted(scores.items(), key=lambda row: (-row[1], row[0]))[:limit]

    def mentioned(self, text):
        """Entities named inside observed text; single characters are ambiguous."""
        value, hits = normalize(text or ""), {}
        for name, rows in self.names.items():
            if len(name) < 2 or name not in value:
                continue
            if not CJK.search(name) and not re.search(rf"(?<![a-z0-9]){re.escape(name)}(?![a-z0-9])", value):
                continue
            for row in rows:
                if len(name) > len(hits.get(row["id"], "")):
                    hits[row["id"]] = name
        return hits


def corpus_path(value=None):
    return value or os.environ.get("TABETAI_FOOD_CORPUS") or None
