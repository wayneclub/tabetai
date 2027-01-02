#!/usr/bin/env python3
"""Build an isolated quality-page preview or a reviewed publication candidate.

No raw evaluation outputs are loaded or copied. The default is a methodology-only
preview. This tool never installs pages in site/ or modifies production navigation.
See content/quality/README.md for the aggregate and approval receipt contracts.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sys
from xml.sax.saxutils import escape as xml_escape

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.build_content import (  # noqa: E402
    ABOUT_META, ABOUT_ORDER, LANGS, document, esc, facts, fill_template, load,
    require_same_keys, site_template,
)

ORIGIN = "https://tabetai.wayneclub.com"
SHA256 = r"[0-9a-f]{64}"
COMMIT_SHA = r"[0-9a-f]{40}"
CODE = r"[A-Za-z0-9][A-Za-z0-9._+-]{0,95}"
RELEASE = r"[0-9]+\.[0-9]+\.[0-9]+(?:-[A-Za-z0-9.-]+)?"
MARKET = r"(?:[A-Z]{2}|MULTI)"
LANES = {"live", "comparator", "fixture", "knowledge_inventory"}
ARMS = {"tabi_skill", "assistant_native", "not_comparison"}
TASKS = {"recommendation", "exact_dish", "availability", "food_knowledge", "mixed"}
UNITS = {"queries", "cases", "rows"}
REASONS = {"not_measured", "insufficient_evidence", "not_applicable", "withheld"}
COUNT_KEYS = {"planned", "captured", "eligible", "judged", "excluded", "abstained",
              "insufficient", "checked_claims", "unknown_claims",
              "exact_dish_planned", "exact_dish_judged"}
# Each metric names its denominator basis and unit. Never mix a query with a
# claim, source row, catalog entry, or a software-test assertion.
METRICS = {
    "evidence_actionable_all": ("planned", "queries"),
    "exact_dish_all": ("exact_dish_planned", "queries"),
    "verified_claim_precision": ("checked_claims", "claims"),
    "availability_confirmed": ("planned", "queries"),
    "critical_failures": ("planned", "queries"),
    "unique_typed": ("planned", "rows"),
    "ambiguous_typed": ("planned", "rows"),
    "no_typed_match": ("planned", "rows"),
    "search_only_without_typed": ("planned", "rows"),
}
KNOWLEDGE_METRICS = {"unique_typed", "ambiguous_typed", "no_typed_match",
                     "search_only_without_typed"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def object_keys(obj, expected, where):
    require(type(obj) is dict and set(obj) == set(expected),
            f"{where}: missing or unexpected fields")


def identifier(value, pattern, where):
    require(type(value) is str and re.fullmatch(pattern, value) is not None,
            f"{where}: invalid identifier")


def integer(value, where):
    require(type(value) is int and 0 <= value <= 2**53 - 1,
            f"{where}: expected non-negative safe integer")


def utc(value, where):
    require(type(value) is str and re.fullmatch(
        r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", value),
        f"{where}: expected UTC timestamp")
    try:
        return datetime.fromisoformat(value[:-1] + "+00:00")
    except ValueError as exc:
        raise ValueError(f"{where}: invalid date") from exc


def strict_json(path):
    def unique(pairs):
        obj = {}
        for key, value in pairs:
            require(key not in obj, "duplicate JSON key")
            obj[key] = value
        return obj

    def nonfinite(value):
        raise ValueError("non-finite JSON number")

    raw = Path(path).read_bytes()
    obj = json.loads(raw, object_pairs_hook=unique, parse_constant=nonfinite)
    return obj, hashlib.sha256(raw).hexdigest()


def validate(data):
    """Validate the public aggregate's exact v1 contract and count semantics."""
    object_keys(data, {"schema_version", "kind", "run_id", "run_kind", "release",
                       "benchmark", "sections"}, "aggregate")
    require(type(data["schema_version"]) is int and data["schema_version"] == 1
            and data["kind"] == "public_quality_aggregate", "aggregate: unknown schema")
    identifier(data["run_id"], CODE, "run_id")
    require(data["run_kind"] in ("synthetic", "observed"), "invalid run_kind")
    release = data["release"]
    object_keys(release, {"version", "sha"}, "release")
    identifier(release["version"], RELEASE, "release.version")
    identifier(release["sha"], COMMIT_SHA, "release.sha")
    bench = data["benchmark"]
    object_keys(bench, {"dataset", "rubric", "started_at_utc", "ended_at_utc",
                        "expires_at_utc"}, "benchmark")
    for key in ("dataset", "rubric"):
        identifier(bench[key], CODE, key)
    start, end, expiry = (utc(bench[key], key) for key in (
        "started_at_utc", "ended_at_utc", "expires_at_utc"))
    require(start <= end < expiry, "benchmark timestamps out of order")
    require(type(data["sections"]) is list and 0 < len(data["sections"]) <= 200,
            "aggregate: expected 1-200 sections")
    ids, cohorts = set(), set()
    for section in data["sections"]:
        validate_section(section)
        key = tuple(section[name] for name in (
            "lane", "arm", "market", "locale", "task", "unit", "platform", "model"))
        require(section["id"] not in ids and key not in cohorts,
                "duplicate section id or cohort")
        ids.add(section["id"])
        cohorts.add(key)
        require(data["run_kind"] == "synthetic" or section["lane"] != "fixture",
                "observed run cannot contain fixture evidence")
    # A comparator is two arms from a single matched protocol, not two unrelated
    # quality measures. The site does not calculate superiority from these arms.
    for sec in data["sections"]:
        if sec["lane"] != "comparator":
            continue
        group = [other for other in data["sections"] if other["lane"] == "comparator"
                 and all(other[key] == sec[key] for key in ("market", "locale", "task", "unit"))
                 and other["source"] == sec["source"]]
        require(len(group) == 2 and {s["arm"] for s in group} == {
            "tabi_skill", "assistant_native"}
                and group[0]["counts"]["planned"] == group[1]["counts"]["planned"]
                and group[0]["comparison_status"] == group[1]["comparison_status"]
                and group[0]["conditions"]["budget_profile"]
                == group[1]["conditions"]["budget_profile"],
                "comparator arms must share protocol, cohort, and planned denominator")
    return data


def validate_section(section):
    object_keys(section, {"id", "lane", "arm", "market", "locale", "task", "unit",
                          "platform", "model", "conditions", "source", "comparison_status", "counts",
                          "metrics"}, "section")
    identifier(section["id"], CODE, "section.id")
    identifier(section["market"], MARKET, "section.market")
    identifier(section["platform"], CODE, "section.platform")
    if section["model"] is not None:
        identifier(section["model"], CODE, "section.model")
    require(section["lane"] in LANES and section["arm"] in ARMS
            and section["locale"] in (*LANGS, "MULTI") and section["task"] in TASKS
            and section["unit"] in UNITS, "invalid section classification")
    conditions = section["conditions"]
    object_keys(conditions, {"session", "tool_profile", "budget_profile"}, "conditions")
    require(conditions["session"] in ("fresh", "personalized", "unknown"), "invalid session")
    for key in ("tool_profile", "budget_profile"):
        if conditions[key] is not None:
            identifier(conditions[key], CODE, f"conditions.{key}")
    lane = section["lane"]
    comparison = lane == "comparator"
    require((section["arm"] != "not_comparison") == comparison, "arm requires comparator lane")
    require(section["comparison_status"] in (
        ("withheld", "matched_reviewed") if comparison else ("not_comparison",)),
        "invalid comparison status")
    source = section["source"]
    object_keys(source, {"kind", "schema_version", "report_sha256", "artifact_sha256"}, "source")
    allowed = {
        "live": ("live_evaluation", 1), "fixture": ("test_fixture", 1),
        "comparator": ("same_host_skill_comparator", 2),
        "knowledge_inventory": ("knowledge_inventory_not_accuracy", 1),
    }
    require(type(source["schema_version"]) is int
            and (source["kind"], source["schema_version"]) == allowed[lane],
            "source schema does not match evidence lane")
    for field in ("report_sha256", "artifact_sha256"):
        identifier(source[field], SHA256, f"source.{field}")
    counts = section["counts"]
    object_keys(counts, COUNT_KEYS, "counts")
    for key, value in counts.items():
        if comparison and key in ("abstained", "insufficient") and value is None:
            continue  # v2 source does not measure these query-level outcomes
        integer(value, f"counts.{key}")
    require(0 <= counts["judged"] <= counts["eligible"] <= counts["captured"] <= counts["planned"]
            and counts["excluded"] == counts["captured"] - counts["eligible"]
            and sum(counts[key] or 0 for key in ("abstained", "insufficient")) <= counts["judged"]
            and counts["exact_dish_planned"] <= counts["planned"]
            and counts["exact_dish_judged"] <= min(counts["judged"], counts["exact_dish_planned"]),
            "inconsistent counts")
    require(type(section["metrics"]) is list and 0 < len(section["metrics"]) <= len(METRICS),
            "invalid metric list")
    seen = set()
    for metric in section["metrics"]:
        object_keys(metric, {"id", "numerator", "denominator", "reason"}, "metric")
        name = metric["id"]
        require(name in METRICS and name not in seen, "unknown or duplicate metric")
        seen.add(name)
        basis, unit = METRICS[name]
        inventory = lane == "knowledge_inventory"
        require((name in KNOWLEDGE_METRICS) == inventory, "inventory is not accuracy")
        if name != "verified_claim_precision":
            require(unit == section["unit"], "metric unit differs from cohort")
        denominator = metric["denominator"]
        numerator = metric["numerator"]
        if denominator is not None:
            integer(denominator, "metric.denominator")
            require(denominator == counts[basis], "metric denominator differs from cohort basis")
        if numerator is None:
            require(metric["reason"] in REASONS, "unmeasured metric requires a reason")
            continue
        integer(numerator, "metric.numerator")
        require(denominator is not None and denominator > 0 and numerator <= denominator
                and metric["reason"] is None, "measured metric requires positive denominator")
        require(inventory or counts["judged"] > 0, "quality metric has no judged evidence")
        if unit == "queries":
            judged_basis = "exact_dish_judged" if name == "exact_dish_all" else "judged"
            require(0 < counts[judged_basis] and numerator <= counts[judged_basis],
                    "no relevant judged queries or numerator exceeds them")
        if name == "availability_confirmed":
            require(section["task"] == "availability", "availability requires an availability cohort")
        if inventory:
            require(numerator <= counts["eligible"], "numerator exceeds eligible source rows")
    require(section["unit"] == "rows" if lane == "knowledge_inventory" else section["unit"] != "rows",
            "invalid inventory unit")
    if lane == "knowledge_inventory":
        typed_keys = {"unique_typed", "ambiguous_typed", "no_typed_match"}
        measured = {m["id"]: m["numerator"] for m in section["metrics"] if m["numerator"] is not None}
        if typed_keys <= set(measured):
            require(sum(measured[key] for key in typed_keys) == counts["planned"],
                    "typed-match partitions must add up to the source rows")
        if {"search_only_without_typed", "no_typed_match"} <= set(measured):
            require(measured["search_only_without_typed"] <= measured["no_typed_match"],
                    "search-only rows must be a subset of no typed match")


def _profile_name(*parts):
    """Public host/model identifier derived from the pinned report labels."""
    require(all(type(part) is str and part.strip() for part in parts), "missing profile label")
    return "+".join(re.sub(r"[^A-Za-z0-9._+-]", "-", part) for part in parts)


def comparator_source(data, section, report):
    """Validate against actual v2 source bytes, not a self-declared pass flag."""
    require(type(report["schema"]) is int and report["schema"] == 2
            and report["scope"] == "same_host_skill_comparator"
            and report["split"] == "full"
            and report["run_kind"] == "independently_sealed_holdout"
            and report["claim_gate"]["passed"] is True
            and report["claim_gate"]["reasons"] == []
            and report["publication_ready"] is False,
            "source comparator is not a passed sealed full-workload report")
    for key in ("registration_sha256", "references_sha256", "captures_sha256", "judgments_sha256"):
        identifier(report[key], SHA256, f"comparator.{key}")
    metadata = report["metadata"]
    require(metadata["checkout_sha"] == data["release"]["sha"]
            and report["workload_sha256"] == section["source"]["artifact_sha256"]
            and report["rubric"] == data["benchmark"]["rubric"]
            and report["sample_unit"] == "prompt"
            and section["task"] == "mixed" and section["unit"] == "queries",
            "comparator source differs from registered aggregate scope")
    for key, expected in (("markets", section["market"]), ("locales", section["locale"])):
        labels = report[key]
        require(type(labels) is list and labels and (
            (len(labels) == 1 and labels[0] == expected) or
            (len(labels) > 1 and expected == "MULTI")), "comparator cohort mismatch")
    start = datetime.fromisoformat(report["captured_from"].replace("Z", "+00:00"))
    end = datetime.fromisoformat(report["captured_until"].replace("Z", "+00:00"))
    require(utc(data["benchmark"]["started_at_utc"], "started_at_utc") <= start <= end
            <= utc(data["benchmark"]["ended_at_utc"], "ended_at_utc"),
            "comparator capture dates not within aggregate window")
    require(section["platform"] == _profile_name(metadata["host"], metadata["host_version"])
            and section["model"] == _profile_name(metadata["model"], metadata["model_version"])
            and section["conditions"]["tool_profile"] == metadata["settings_sha256"]
            and section["conditions"]["budget_profile"] == report["registration_sha256"],
            "comparator host/model/settings/budget not bound to registration")
    from tools.food_eval.host_protocol import SIZES
    arm = report["arms"][section["arm"]]
    require(arm["planned"] == SIZES["full"], "comparator source is not the full registered workload")
    require(section["counts"]["abstained"] is None and section["counts"]["insufficient"] is None,
            "unmeasured comparator outcome counts must remain null")
    count_map = dict(planned=arm["planned"], captured=arm["captured"],
                     eligible=arm["eligible"]["numerator"], judged=arm["judged"]["numerator"],
                     checked_claims=arm["verified_claim_precision"]["denominator"],
                     unknown_claims=arm["unknown_claims"],
                     exact_dish_planned=arm["exact_dish_all"]["denominator"],
                     exact_dish_judged=arm["exact_dish_judged"])
    require(all(section["counts"][key] == value for key, value in count_map.items()),
            "comparator arm counts differ from source")
    required = {"evidence_actionable_all", "exact_dish_all", "verified_claim_precision",
                "critical_failures"}
    require({m["id"] for m in section["metrics"]} == required,
            "comparator candidate must report all supported quality outcomes")
    for metric in section["metrics"]:
        name = metric["id"]
        if name == "critical_failures":
            numerator = arm[name] if count_map["judged"] else None
            denominator = count_map["planned"]
        else:
            ratio = arm[name]
            numerator = ratio["numerator"] if ratio["ratio"] is not None else None
            denominator = ratio["denominator"]
        require((metric["numerator"], metric["denominator"]) == (numerator, denominator),
                "comparator metric differs from source")


def bound_source_reports(data, reports):
    """Verify every cited report is supplied verbatim and check supported projections.

    Only reviewed machine summaries are passed; raw captures never reach HTML.
    """
    require(set(reports) == {s["source"]["report_sha256"] for s in data["sections"]},
            "source reports must exactly match cited report digests")
    for section in data["sections"]:
        source = section["source"]
        report = reports[source["report_sha256"]]
        lane = section["lane"]
        if lane == "comparator":
            comparator_source(data, section, report)
        elif lane == "knowledge_inventory":
            require(report["scope"] == source["kind"]
                    and type(report["schema_version"]) is int and report["schema_version"] == 1
                    and report["runtime"]["catalog_db_sha256"] == source["artifact_sha256"],
                    "inventory source schema or catalog digest differs")
            runtime = report["runtime"]
            if section["platform"] == "kfpi":
                require(section["market"] == "KR", "KFPI row inventory must be KR-scoped")
                row = runtime["kfpi_exact_typed"]
            else:
                require(section["platform"] == "curated", "unknown inventory partition")
                row = runtime["curated_exact_typed"][section["market"]]
            counts = section["counts"]
            require(all(counts[key] == row["rows"] for key in ("planned", "captured", "eligible"))
                    and all(counts[key] == 0 for key in COUNT_KEYS - {"planned", "captured", "eligible"}),
                    "inventory row count differs or invents adjudication")
            require({m["id"] for m in section["metrics"]} == KNOWLEDGE_METRICS,
                    "inventory candidate must report every bounded partition")
            require(all(m["numerator"] == row[m["id"]] and m["denominator"] == row["rows"]
                        for m in section["metrics"]), "inventory metric differs from source")
        elif lane == "live":
            # A reviewed live summary must use the exact versioned aggregate
            # projection. Nothing is inferred from unstructured observations.
            require(report["scope"] == "live_evaluation"
                    and type(report["schema_version"]) is int and report["schema_version"] == 1
                    and report["release_sha"] == data["release"]["sha"]
                    and report["dataset"] == data["benchmark"]["dataset"]
                    and report["artifact_sha256"] == source["artifact_sha256"],
                    "live report identity differs")
            require(report["sections"][section["id"]] == {
                "counts": section["counts"], "metrics": section["metrics"],
                "market": section["market"], "locale": section["locale"],
                "task": section["task"], "unit": section["unit"],
                "platform": section["platform"], "model": section["model"],
                "conditions": section["conditions"]}, "live report result differs")
        else:
            raise ValueError("fixture report cannot support a publication candidate")


def approval_gate(data, aggregate_sha256, approval, *, as_of, evidence_sha256, human_review_sha256):
    """Fail closed for publication candidates; receipt is an operator-attested record.

    This verifies binding and declared approvals, not a human identity/signature.
    A release reviewer must inspect the independent evidence before authoring it.
    """
    validate(data)
    object_keys(approval, {"schema_version", "kind", "scope", "aggregate_sha256",
                           "release_sha", "dataset", "report_sha256s",
                           "evidence_receipt_sha256", "human_review_receipt_sha256",
                           "reviewed_at_utc", "locales", "status"}, "approval")
    require(type(approval["schema_version"]) is int and approval["schema_version"] == 1
            and approval["kind"] == "independent_aggregate_review"
            and approval["scope"] == "public_quality_candidate"
            and approval["status"] == "reviewed_real_capture_and_public_rights",
            "approval: missing publication review")
    for key in ("aggregate_sha256", "evidence_receipt_sha256", "human_review_receipt_sha256"):
        identifier(approval[key], SHA256, key)
    require(approval["evidence_receipt_sha256"] == evidence_sha256
            and approval["human_review_receipt_sha256"] == human_review_sha256
            and evidence_sha256 != human_review_sha256, "receipt digest mismatch or receipts not independent")
    require(approval["aggregate_sha256"] == aggregate_sha256
            and approval["release_sha"] == data["release"]["sha"]
            and approval["dataset"] == data["benchmark"]["dataset"]
            and type(approval["locales"]) is list and sorted(approval["locales"]) == sorted(LANGS),
            "approval is not bound to this aggregate, release, dataset, and locales")
    digests = sorted({s["source"]["report_sha256"] for s in data["sections"]})
    require(type(approval["report_sha256s"]) is list
            and sorted(approval["report_sha256s"]) == digests,
            "approval is not bound to every source report")
    bench = data["benchmark"]
    reviewed = utc(approval["reviewed_at_utc"], "approval.reviewed_at_utc")
    require(utc(bench["ended_at_utc"], "ended_at_utc") <= reviewed <= as_of
            < utc(bench["expires_at_utc"], "expires_at_utc"),
            "approval is premature, future-dated, or expired")
    require(data["run_kind"] == "observed" and any(
        s["lane"] in ("live", "comparator") and s["counts"]["judged"] > 0
        and any(m["numerator"] is not None for m in s["metrics"])
        for s in data["sections"]), "no reviewed real-capture measurement")
    require(all(s["lane"] != "comparator" or s["comparison_status"] == "matched_reviewed"
                for s in data["sections"]), "comparator claim gate is closed")
    require(all(s["lane"] != "comparator" or (
        s["conditions"]["session"] == "fresh" and s["conditions"]["budget_profile"]
        and s["conditions"]["tool_profile"] and s["model"])
        for s in data["sections"]), "comparator session, budget, tools, or model is unknown")
    return data


def labels(lang):
    value = load(f"i18n/site/quality-{lang}.json")
    require_same_keys(f"quality {lang}", load("i18n/site/quality-en.json"), value)
    return value


def route(lang):
    return "/quality/" + ABOUT_META[lang][0]


def term(label, value):
    return f"<div><dt>{esc(label)}</dt><dd>{value}</dd></div>"


def metric_html(metric, text):
    name = metric["id"]
    basis, unit = METRICS[name]
    n, d = metric["numerator"], metric["denominator"]
    if n is None:
        value = esc(text["reason"][metric["reason"]])
        if d is not None:
            value += f' <span class="quality-denominator">({esc(text["counts"][basis])}: {d})</span>'
    else:
        # Counts remain exactly identical across locales. No extrapolated
        # percentages, rank badge, trend or claim of a winner.
        value = f'<strong class="quality-ratio" data-numerator="{n}" data-denominator="{d}">{n} / {d}</strong>'
    return (f'<div class="quality-metric" data-metric="{name}">'
            f'<dt>{esc(text["metrics"][name])}</dt><dd>{value}</dd>'
            f'<dd class="quality-denominator">{esc(text["counts"][basis])} · {esc(text["unit"][unit])}</dd></div>')


def section_html(section, text):
    counts = section["counts"]
    meta = "".join(term(text["fields"][key], esc(section[key] or text["unknown"]))
                   for key in ("market", "locale", "platform", "model"))
    meta += term(text["fields"]["task"], esc(text["task"][section["task"]]))
    if section["arm"] != "not_comparison":
        meta += term(text["fields"]["arm"], esc(text["arm"][section["arm"]]))
        meta += term(text["fields"]["comparison_status"], esc(text["comparison"][section["comparison_status"]]))
    conditions = section["conditions"]
    meta += term(text["fields"]["session"], esc(text["session"][conditions["session"]]))
    meta += "".join(term(text["fields"][key], esc(conditions[key] or text["unknown"]))
                    for key in ("tool_profile", "budget_profile"))
    entries = "".join(metric_html(metric, text) for metric in section["metrics"])
    accounting = "".join(term(text["counts"][key], esc(text["reason"]["not_measured"]) if counts[key] is None else str(counts[key]))
                         for key in ("planned", "captured", "eligible", "judged", "excluded",
                                     "abstained", "insufficient", "checked_claims", "unknown_claims",
                                     "exact_dish_planned", "exact_dish_judged"))
    source = section["source"]
    evidence = "".join(term(text["fields"][key], esc(str(source[key]))) for key in (
        "kind", "schema_version", "report_sha256", "artifact_sha256"))
    return (f'<section class="quality-section"><h2>{esc(text["lane"][section["lane"]])}'
            f' · {esc(section["market"])}</h2><dl class="quality-meta">{meta}</dl>'
            f'<dl class="quality-metrics">{entries}</dl>'
            f'<details><summary>{esc(text["evidence_details"])}</summary>'
            f'<dl class="quality-meta">{accounting}{evidence}</dl></details></section>')


def _page(lang, data, *, preview=True):
    text = labels(lang)
    site = facts()
    link = "".join(f'<a href="{route(other)}" lang="{ABOUT_META[other][1]}"'
                   + (' aria-current="page"' if other == lang else "")
                   + f'>{esc(site["language_names"][other])}</a>' for other in ABOUT_ORDER)
    languages = f'<nav class="quality-languages" aria-label="{esc(text["languages"])}">{link}</nav>'
    notice = text["preview"] if preview else text["snapshot"]
    summary = ""
    sections = ""
    if data is not None:
        summary = term(text["fields"]["run_id"], esc(data["run_id"]))
        summary += "".join(term(text["fields"][key], esc(data["release"][key]))
                          for key in ("version", "sha"))
        summary += "".join(term(text["fields"][key], f'<time datetime="{data["benchmark"][key]}">'
                                f'{data["benchmark"][key]}</time>') for key in (
                                "started_at_utc", "ended_at_utc", "expires_at_utc"))
        summary += "".join(term(text["fields"][key], esc(data["benchmark"][key]))
                           for key in ("dataset", "rubric"))
        summary = f'<dl class="quality-meta">{summary}</dl>'
        sections = "".join(section_html(section, text) for section in data["sections"])
    else:
        sections = f'<p class="quality-notice">{esc(text["awaiting"])}</p>'
    values = {key: esc(text[key]) for key in (
        "heading", "intro", "method_title", "method_body", "method_link", "limits", "freshness")}
    values.update(notice=esc(notice), languages=languages, summary=summary, sections=sections)
    content = fill_template(site_template("quality-template.html"), values)
    html = document(lang, site, route="quality", title=text["heading"] + " | Tabetai",
                    description=text["intro"], og_description=text["intro"], content=content)
    css = (ROOT / "content/site/quality.css").read_text(encoding="utf-8")
    html = html.replace("</head>", f"<style>\n{css}</style>\n</head>")
    if preview:
        # A preview has no public SEO identity, even with test counts. Browser
        # testing can use this local route but public crawlers must not index it.
        html = re.sub(r'^<link rel="(?:canonical|alternate)"[^\n]*>\n', "", html, flags=re.M)
        html = re.sub(r'^<meta property="og:url"[^\n]*>\n', "", html, flags=re.M)
        html = html.replace("</head>", '<meta name="robots" content="noindex,nofollow">\n</head>')
    return html


def sitemap_rows(data):
    """Only reviewed publication candidates receive canonical sitemap rows."""
    day = data["benchmark"]["ended_at_utc"][:10]
    alternates = "".join(
        f'<xhtml:link rel="alternate" hreflang="{ABOUT_META[lang][1]}" href="{ORIGIN}{route(lang)}"/>'
        for lang in LANGS
    ) + f'<xhtml:link rel="alternate" hreflang="x-default" href="{ORIGIN}{route("en")}"/>'
    return "\n".join(f'<url><loc>{xml_escape(ORIGIN + route(lang))}</loc>'
                      f'<lastmod>{day}</lastmod>{alternates}</url>' for lang in LANGS)


def write_candidate(output, *, aggregate_path=None, approval_path=None,
                    evidence_receipt=None, human_review_receipt=None, source_report_paths=()):
    """Generate only into an empty, isolated staging directory."""
    output = Path(output).resolve()
    site = (ROOT / "site").resolve()
    require(output != site and site not in output.parents and output not in site.parents,
            "quality output must be outside the public site tree")
    require(not output.exists() or (output.is_dir() and not any(output.iterdir())),
            "quality output must be an empty directory")
    data = digest = None
    if aggregate_path is not None:
        data, digest = strict_json(aggregate_path)
        validate(data)
    preview = approval_path is None
    if not preview:
        require(data is not None, "approval requires an aggregate")
        approval, _ = strict_json(approval_path)
        require(evidence_receipt is not None and human_review_receipt is not None,
                "approval requires separate evidence and independent human review receipts")
        reports = {}
        for path in source_report_paths:
            report, report_digest = strict_json(path)
            require(report_digest not in reports, "duplicate source report")
            reports[report_digest] = report
        bound_source_reports(data, reports)
        approval_gate(data, digest, approval, as_of=datetime.now(timezone.utc),
                      evidence_sha256=hashlib.sha256(Path(evidence_receipt).read_bytes()).hexdigest(),
                      human_review_sha256=hashlib.sha256(Path(human_review_receipt).read_bytes()).hexdigest())
    else:
        require(evidence_receipt is None and human_review_receipt is None and not source_report_paths,
                "receipts require an approval record")
        if data is not None:
            require(data["run_kind"] == "synthetic", "preview accepts synthetic data only")
    pages = {lang: _page(lang, data, preview=preview) for lang in LANGS}
    for lang, markup in pages.items():
        target = output / route(lang).lstrip("/") / "index.html"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(markup, encoding="utf-8")
    if not preview:
        # A fragment for explicit integration review; not the site's sitemap.
        (output / "quality-sitemap.fragment.xml").write_text(sitemap_rows(data) + "\n", encoding="utf-8")
    return "preview" if preview else "reviewed candidate"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True)
    parser.add_argument("--aggregate")
    parser.add_argument("--approval")
    parser.add_argument("--evidence-receipt")
    parser.add_argument("--human-review-receipt")
    parser.add_argument("--source-report", action="append", default=[])
    args = parser.parse_args()
    try:
        state = write_candidate(args.output, aggregate_path=args.aggregate, approval_path=args.approval,
                                evidence_receipt=args.evidence_receipt,
                                human_review_receipt=args.human_review_receipt,
                                source_report_paths=args.source_report)
    except (ValueError, OSError, TypeError, KeyError) as exc:
        parser.error(str(exc))
    print(f"Quality {state} generated; no site files changed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
