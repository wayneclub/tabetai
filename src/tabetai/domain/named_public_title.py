"""Conservative lexical matching of a native public specialty, never menu proof.

Consume the unique names-only identity resolved by the application. A
printed name remains a public-source observation of that branch, not a fact
about a recipe, a guest's diet, current service, or an operator's menu.
"""
from dataclasses import dataclass
import re

from tabetai.domain.context_evidence import _NEGATED, _text, menu_matches
from tabetai.knowledge.db_schema import normalize

# A small neutral presentation vocabulary, not names of cuisines or ingredients.
# Strip at most two leading labels; never look for arbitrary interior substrings.
_PRESENTATION = re.compile(r"^(?:本店招牌|招牌|[銅铜][鍋锅]|大份|小份)\s*")
_NUMERIC_LABEL = re.compile(r"^[0-9]{1,4}(?![0-9])\s*(?=[\u3400-\u9fff])")
# The original positive-title exclusions additionally apply. Single-character
# negations are checked against the requested labels below, not arbitrary
# names (e.g. the literal fig name 無花果).
_AMBIGUOUS_TITLE = re.compile(r"(?:沒有|没有|不含|不加|不[用含加]|口味|香精|香料|代替|替代|"
                              r"仿|類似|类似|味(?:道|型)|flavou?r(?:ing|ed|s)?\b)", re.I)


@dataclass(frozen=True)
class PublicTitleMatcher:
    requested: str
    kind: str
    labels: tuple

    def matches(self, title):
        if not (title := _text(title)):
            return False
        title = normalize(title)
        if not title or _NEGATED.search(title) or _AMBIGUOUS_TITLE.search(title):
            return False
        if self.kind == "ambiguous":
            return False
        labels = self.labels or (self.requested,)
        if any(re.search(r"(?:[無无沒没]|去掉|去除)\s*" + re.escape(v), title)
               for v in labels if v and not v.isascii()):
            return False
        if self.kind == "literal":
            return title == self.requested
        if title == self.requested:
            return True
        for _ in range(2):
            stripped = _PRESENTATION.sub("", title, count=1)
            if stripped == title:
                stripped = _NUMERIC_LABEL.sub("", title, count=1)
            if stripped == title:
                break
            title = stripped
        if self.kind == "dish":
            # A canonical exact label (not a prefix) prevents an unrelated
            # family such as ice cream from matching a shaved-ice request.
            return title in self.labels
        if any(v + "味" in title for v in self.labels):
            return False
        return bool(menu_matches(title, {v: "requested" for v in self.labels}))
