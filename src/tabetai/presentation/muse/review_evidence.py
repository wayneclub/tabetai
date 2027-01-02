"""Shared native HTML for measured review evidence. No provider calls or ranking."""
from tabetai.domain.platforms import facts
from tabetai.domain.review_aspects import visible_aspects
from tabetai.domain.review_comparison import observed_signals
from tabetai.presentation.muse.common import _esc, _t, face_row


def _source(name):
    return facts(name).rating or facts(name).badge or name


def _details(args, title, lines):
    if not lines:
        return ""
    return ('<details class="sell-note" style="display:block;margin:5px 0;overflow-wrap:anywhere">'
            f'<summary style="cursor:pointer;font-weight:600">{_esc(title)}</summary>'
            + "".join(f'<div style="margin:4px 0">{_esc(line)}</div>' for line in lines)
            + "</details>")


def review_rows(args, row, info, pill):
    chips, lines = [], []
    for item in observed_signals(args, row, info):
        sources, ns = item.get("sources") or [], item.get("n") or []
        if not sources or not ns:
            continue
        label = _t(args, "review_signal_" + item["label"])
        source = " / ".join(_source(src) for src in sources)
        kind = item["kind"]
        if kind == "distribution":
            if len(sources) != 1 or len(ns) != 1:
                continue
            line = _t(args, "review_signal_histogram", source=source, n=ns[0],
                      basis=_t(args, "review_signal_basis_" + item["basis"]),
                      low=f'{item["low_share"]:.0%}', high=f'{item["high_share"]:.0%}',
                      top=f'{item["top_share"]:.0%}')
        elif kind == "platform_difference":
            if len(sources) != len(ns):
                continue
            line = _t(args, "review_signal_calibration",
                      sources=" / ".join(f"{_source(s)}: {n}" for s, n in zip(sources, ns)),
                      peers=item["matched_n"], calibration=item["calibration_n"],
                      date=item["as_of"])
        elif kind == "review_frequency":
            line = _t(args, "review_signal_frequency", source=source,
                      prior=item["prior_start"], recent=item["recent_start"], end=item["end"],
                      a=ns[0], b=ns[1])
        else:
            if len(ns) != 2 or len(sources) != 1:
                continue
            line = _t(args, "review_signal_trend", source=source,
                      prior=item["prior_start"], recent=item["recent_start"], end=item["end"],
                      a=item["high"][0], na=ns[0], b=item["high"][1], nb=ns[1])
        chips.append(pill(f"{label} · {source}", "tag", "chat"))
        lines.append(line)
    aspects = visible_aspects(row, info)
    for item in aspects:
        text = _t(args, "review_native_aspect",
                  aspect=_t(args, "review_aspect_" + item["aspect"]), value=f'{item["value"]:.2f}',
                  maximum=item["maximum"], source=_source(item["source"]), n=item["n"],
                  total=item["sample_n"])
        chips.append(pill(text, "tag", "chat"))
    if aspects:
        lines.append(_t(args, "review_native_caveat"))
    return face_row("", "".join(chips)) + _details(args, _t(args, "review_signal_details"), lines)


def price_rows(args, item):
    """The lowest comparable price is not a judgment about food quality/value."""
    if not item:
        return ""
    line = _t(args, "comparable_price_evidence", source=_source(item["source"]), n=item["n"],
              low=f'{item["low"]:g}', high=f'{item["high"]:g}', currency=item["currency"],
              meal=_t(args, "comparable_meal_" + item["meal"]),
              portion=_t(args, "comparable_portion_" + item["portion"]),
              tax=_t(args, "comparable_tax_" + item["tax"]),
              fee=_t(args, "comparable_fee_" + item["fee"]), date=item["observed_on"])
    return _details(args, _t(args, "comparable_price_details"), [line])


def provisional_context_row(args, info, pill):
    """Unreviewed context is a direction for discovery, never a venue fact."""
    context = info.get("provisional_context")
    if (not isinstance(context, dict)
            or context.get("basis") != "provisional_context_direction_not_menu_or_seat_confirmation"
            or not isinstance(context.get("matches"), list)
            or not any(isinstance(m, dict) and m.get("evidence_tier") == "provisional"
                       for m in context["matches"])):
        return ""
    return face_row("", pill(_t(args, "provisional_context_label"), "tag", "chat"))
