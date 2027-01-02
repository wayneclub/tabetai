"""A separate, non-bookable native widget for evidence below the ranked threshold."""
from pathlib import Path

from tabetai.domain.platforms import facts
from tabetai.localization.i18n import _lang, _t
from tabetai.presentation.muse.assets import CARD_CSS
from tabetai.presentation.muse.common import _esc
from tabetai.presentation.muse.dietary_confirmation import confirmation_alert


def _section(args, kind, entries):
    lines = []
    for entry in entries:
        source = entry.get("source_provider") or entry.get("provider")
        label = facts(source).badge or facts(source).rating or source or ""
        title = entry.get("printed_title") if kind == "specialty" else None
        # The visible evidence is literal source text, not active HTML, a
        # booking link, a rating, an availability claim, or a ranking choice.
        detail = " · ".join(_esc(part) for part in (title, label) if part)
        lines.append(f'<li><b>{_esc(entry["name"])}</b><span>{detail}</span></li>')
    return (f'<section><h2>{_esc(_t(args, "food_lead_" + kind))}</h2>'
            f'<p>{_esc(_t(args, "food_lead_" + kind + "_note"))}</p>'
            f'<ul>{"".join(lines)}</ul></section>')


def publish_leads(args, summary):
    """Write a sidecar only for real leads. Never add it to the ranked card list."""
    groups = [("specialty", summary.get("named_food_advisories") or []),
              ("general", summary.get("context_alternatives") or [])]
    if not any(rows for _, rows in groups):
        return {}
    sections = "".join(_section(args, kind, rows) for kind, rows in groups if rows)
    title = _t(args, "food_lead_title")
    style = (".food-leads .body{padding:16px}.food-leads section+section{margin-top:16px}"
             ".food-leads p,.food-leads li{font-size:var(--fs-body);line-height:1.5;margin-top:6px}"
             ".food-leads ul{list-style:none}.food-leads li{padding-top:6px;border-top:1px solid var(--c-line)}"
             ".food-leads li span{display:block;color:var(--c-muted);font-size:var(--fs-small)}"
             ".food-leads{overflow-wrap:anywhere}")
    markup = (f'<!doctype html><html lang="{_esc(_lang(args))}"><head><meta charset="utf-8">'
              '<meta name="viewport" content="width=device-width, initial-scale=1">'
              f'<title>{_esc(title)}</title><style>{CARD_CSS}{style}</style></head>'
              f'<body><article class="card food-leads" aria-label="{_esc(title)}"><div class="body">'
              f'{confirmation_alert(args, summary.get("dietary_confirmation"))}{sections}'
              '</div></article></body></html>')
    path = Path(args.out_dir) / "food-leads.html"
    path.write_text(markup, encoding="utf-8")
    return {"food_leads_html": str(path), "food_leads_label": title}
