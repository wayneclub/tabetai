#!/usr/bin/env python3
"""Render an isolated, noindex food-name neighborhood from the bundled catalog only."""
import argparse
from collections import deque
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "src")]
from tabetai.knowledge.catalog import bundled_catalog
from tools.build_content import ABOUT_META, LANGS, document, esc, facts, require_same_keys
from tools.quality_scorecard import require, term

ASSETS = ROOT / "content/graph"
SEEDS = ("dish_variant:beef_noodle_soup", "soba", "gelato", "grilled_meat")
INITIAL, MOBILE, DESKTOP = (12, 20), (12, 18), (30, 50)
RELATIONS = ("narrower", "broader", "related")
SOURCE = "food.db · relation / ref / entity"
# Canonical (older) identity -> current core entry. The stored relation is
# defined from the older entry's perspective, not from the row's core_pk.
NEAR = """
SELECT old.id, json_extract(rel.payload,'$.relation'), core.id
FROM relation rel JOIN entity core ON rel.core_pk=core.pk
JOIN ref r ON r.pk=rel.old_ref_pk JOIN entity old ON old.pk=r.canonical_pk
WHERE old.pk != core.pk AND (old.id=? OR core.id=?)
AND json_extract(rel.payload,'$.relation') IN ('broader','narrower','related')
ORDER BY old.id,core.id LIMIT 51"""


def projection(seed):
    require(seed in SEEDS, "only curated public vocabulary seeds may be projected")
    with bundled_catalog() as cat:
        # Two-hop staging envelope for one-hop focus interactions. Do not
        # serialize the full graph, author notes, raw profiles, receipts or queries.
        pending = deque([(seed, 0)])
        seen, edges, capped = {seed}, [], False
        while pending:
            focus, depth = pending.popleft()
            if depth >= 2:
                continue
            near = cat._rows(NEAR, (focus, focus))
            # Query cap is one greater than the edge budget. If hit, indicate
            # clipping rather than making up the size of an unmeasured graph.
            capped |= len(near) > DESKTOP[1]
            for a, relation, b in near:
                if (a, relation, b) in edges:
                    continue
                if len(edges) >= DESKTOP[1]:
                    capped = True
                    continue
                new = {a,b} - seen
                if len(seen) + len(new) > DESKTOP[0]:
                    capped = True
                    continue
                edges.append((a, relation, b))
                seen.update(new)
                pending.extend((k, depth+1) for k in sorted(new))
        names = {}
        for ident in sorted(seen):
            refs = cat.by_canonical(ident)
            row = next((r for r in refs if r["id"] == ident), None)
            require(row is not None, "preview identity lacks its own public label")
            names[ident] = {lang: label for lang, label in row["payload"]["labels"].items()
                            if lang in LANGS and isinstance(label, str) and 0 < len(label) <= 160}
        descriptor = json.loads((ROOT/"src/tabetai/knowledge/food-manifest.json").read_text())
        require(descriptor["db"]["sha256"] == cat.db_sha256, "catalog changed during preparation")
        return dict(seed=seed, nodes=names, edges=edges, version=(ROOT/"VERSION").read_text().strip(),
                    revision=cat.revision, db_sha256=cat.db_sha256,
                    built_at=descriptor["built_at"], capped=capped)


def neighborhood(data, center, budget):
    seen = {center}
    kept = []
    for edge in data["edges"]:
        a, _, b = edge
        if center not in (a, b) or len(kept) >= budget[1] or len(seen | {a,b}) > budget[0]:
            continue
        seen.update([a,b]); kept.append(edge)
    return sorted(seen), kept


def labels(lang):
    all_text = json.loads((ASSETS / "labels.json").read_text())
    require(set(all_text) == set(LANGS), "missing graph locale")
    require_same_keys("graph labels: "+lang, all_text["en"], all_text[lang])
    return all_text[lang]


def page(lang, data):
    t = labels(lang)
    node_ids = [data["seed"], *sorted(set(data["nodes"]) - {data["seed"]})]
    def key(ident):
        return str(node_ids.index(ident) + 1)
    def label(ident):
        names = data["nodes"][ident]
        code = lang if names.get(lang) else "en"
        return names.get(code, ident), code
    def named(ident):
        title, code = label(ident)
        fallback = "" if code == lang else f' <small>({esc(t["fallback"])}: {esc(code)})</small>'
        return f'<span lang="{esc(code)}">{esc(title)}</span>{fallback}'
    def edge_li(edge):
        a, rel, b = edge
        return f'<li data-a="{key(a)}" data-b="{key(b)}">{named(a)} <b>{esc(t[rel])}</b> {named(b)}</li>'

    first_nodes, first = neighborhood(data, data["seed"], (min(MOBILE[0],INITIAL[0]), min(MOBILE[1],INITIAL[1])))
    main_list = ''.join(edge_li(e) for e in first)
    selects = "".join(f'<option value="{key(n)}">{esc(label(n)[0])} · {key(n)}</option>' for n in node_ids)
    data_nodes = [(key(n),label(n)[0]) for n in node_ids]
    data_edges = [(key(a),t[r],key(b)) for a,r,b in data["edges"]]
    # A one-hop view per node also works offline with no scripts; the archive
    # remains hard-bounded and exposes only the public projection above.
    static = []
    for node in node_ids:
        _, adjacent = neighborhood(data, node, MOBILE)
        static.append(f'<details><summary>{named(node)}</summary><ol>'
                      + ''.join(edge_li(e) for e in adjacent)+'</ol></details>')
    meta = "".join(term(t[k],esc(str(v))) for k,v in (("source", SOURCE), ("version",data["version"]),
            ("revision",data["revision"]), ("build",data["built_at"]), ("hash",data["db_sha256"]),
            ("tier",t["tier_value"]), ("retained",f'{len(node_ids)} / {len(data["edges"])}'),
            ("reviewed",0), ("source_count",1), ("capped",t["capped_yes"] if data["capped"] else t["capped_no"])))
    payload = json.dumps(dict(nodes=data_nodes, edges=data_edges,
            limits={"initial":INITIAL,"mobile":MOBILE,"desktop":DESKTOP}, reset=key(data["seed"]),
            selected=t["selected"], empty=t["empty"], key=t["index"], visible=t["visible"]), ensure_ascii=False)
    payload = payload.replace("<","\\u003c").replace(">","\\u003e").replace("&","\\u0026")
    content = f'''<article class="graph-atlas"><p class="graph-eyebrow">{esc(t["scope"])}</p>
<h1>{esc(t["title"])}</h1><p>{esc(t["intro"])}</p>
<section><h2>{esc(t["neighborhood"])}</h2><div id="graph-controls" hidden>
<label for="graph-focus">{esc(t["focus"])}</label> <select id="graph-focus">{selects}</select>
<button id="graph-reset" type="button">{esc(t["restore"])}</button>
<p id="graph-status" aria-live="polite" aria-atomic="true"></p>
<svg viewBox="0 0 440 210" id="graph-map" role="img" aria-label="{esc(t["map"])}"></svg>
</div><noscript><p>{esc(t["noscript"])}</p></noscript>
<h3>{esc(t["list"])}</h3><p id="graph-visible">{esc(t["visible"])}: {len(first_nodes)} / {len(first)}</p><ol id="graph-list">{main_list}</ol>
<noscript>{''.join(static)}</noscript></section>
<section><h2>{esc(t["evidence"])}</h2><dl>{meta}</dl><p>{esc(t["gap"])}</p>
<p>{esc(t["notes"])}</p><p>{esc(t["limits"])}</p></section></article>
<script id="graph-data" type="application/json">{payload}</script><script defer src="/graph/atlas.js"></script>'''
    markup = document(lang, facts(), route="graph", title=t["title"]+" | Tabetai", description=t["scope"],
                      og_description=t["scope"],content=content,analytics=False)
    markup = re.sub(r'^<(?:link rel="(?:canonical|alternate)"|meta property="og:url")[^\n]*>\n', "", markup, flags=re.M)
    return markup.replace("</head>", '<meta name="robots" content="noindex,nofollow">\n<link rel="stylesheet" href="/graph/atlas.css">\n</head>')


def write_preview(output, seed=SEEDS[0]):
    output = Path(output).resolve()
    site = (ROOT / "site").resolve()
    require(output != site and site not in output.parents, "preview cannot write into site/")
    require(not output.exists() or (output.is_dir() and not any(output.iterdir())),
            "preview output must be an empty directory")
    data = projection(seed)
    pages = {lang: page(lang, data) for lang in LANGS}
    for lang, html in pages.items():
        target = output/"graph"/ABOUT_META[lang][0]/"index.html"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(html,encoding="utf-8")
    for asset in ("atlas.js","atlas.css"):
        (output/"graph"/asset).write_bytes((ASSETS/asset).read_bytes())
    return dict(kind="unpublished_local_identity_preview", locales=len(pages), nodes=len(data["nodes"]),
                edges=len(data["edges"]), database_sha256=data["db_sha256"])


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output",required=True,type=Path)
    p.add_argument("--seed",choices=SEEDS,default=SEEDS[0])
    a=p.parse_args()
    try:
        print(json.dumps(write_preview(a.output,a.seed)))
    except (ValueError,OSError) as e:
        p.exit(2,f"graph preview: {e}\n")


if __name__ == "__main__":
    main()
