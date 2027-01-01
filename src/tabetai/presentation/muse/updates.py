"""Edit generated Muse text without modifying attributes or executable content."""
import re

from tabetai.localization.i18n import _translate_text
from tabetai.presentation.muse.common import _esc, _markup_summary
from tabetai.presentation.muse.recommendation import _strip_no_online

_REVIEW = re.compile(r"<!--rs-start-->.*?<!--rs-end-->", re.S)
# Generated markup only. Preserve attributes, inline media, CSS and widget code.
_PROTECTED = re.compile(r'(<h2\b[^>]*>.*?</h2>|<small data-source-label[^>]*>.*?</small>|'
                        r'<span data-source-label[^>]*>.*?</span>|<div class="meta">.*?</div>|'
                        r'<a href="https://maps.google.com/[^>]*>.*?</a>|<!--.*?-->|<script\b.*?</script>|<style\b.*?</style>|<[^>]*>)', re.I | re.S)


def _translate_visible(document, changes):
    if not changes:
        return document
    pattern = re.compile("|".join(map(re.escape, sorted(changes, key=len, reverse=True))))
    parts = _PROTECTED.split(document)
    for index in range(0, len(parts), 2):
        parts[index] = pattern.sub(lambda match: changes[match[0]], parts[index])
    return "".join(parts)


_TRANSLATION_MARKER=re.compile(r'(?:<!--.*?-->|<script\b.*?</script>|<style\b.*?</style>)|(<span(?=[^>]*\bdata-translation-id="([0-9a-f]{32})")[^>]*>)([^<]*)(</span>)',re.I|re.S)


def edit_translation_ids(document, changes):
    """Apply only renderer-owned simple text nodes, never a matching source substring."""
    seen=set()
    def replace(match):
        key=match[2]
        if key not in changes:
            return match[0]
        seen.add(key)
        return match[1]+_esc(changes[key])+match[4]
    return _TRANSLATION_MARKER.sub(replace,document), seen


def edit_card(document, changes, text, row, lang):
    escaped = {_esc(key): _esc(value) for key, value in changes.items()}
    translated = _translate_visible(document, escaped)
    if text and row.get("online_booking") is False:
        text = _strip_no_online(text)
    if not text or not _REVIEW.search(translated):
        return translated, translated != document, None
    text = _translate_text(text, lang)
    block = f'<!--rs-start--><div class="rev">{_markup_summary(text)}</div><!--rs-end-->'
    return _REVIEW.sub(lambda _: block, translated), translated != document, text
