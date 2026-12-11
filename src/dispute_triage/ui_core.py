"""Plain helpers behind the interactive app. Nothing here imports Streamlit, so all of it is easy to test.

The rule trace is not computed here. It comes from policy_engine.explain, which uses the same code as
policy_engine.decide, so the app and the pipeline cannot disagree about a case.
"""
from __future__ import annotations

import csv
import html
import itertools
import json
import os
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from dispute_triage.dashboard import Run, load_runs, row_match, row_route, row_rule, run_metrics  # noqa: F401
from dispute_triage.evaluate import _truthy, predicted
from dispute_triage.facts import DOWNGRADE, FACT_SOURCES, JUDGMENT_FACTS, FactAnswer, _quote_problem
from dispute_triage.policy_engine import (DEFAULT_RULES_PATH, NUMBER_OPS, PolicyConfigError, RuleSet, RuleTrace,
                                          decide, explain)

# ---------------------------------------------------------------------------
# The case form
# ---------------------------------------------------------------------------

CASE_FIELDS: Tuple[str, ...] = (
    "dispute_id", "customer_id", "amount_usd", "merchant", "category", "days_since_transaction",
    "customer_reason", "customer_narrative", "delivery_confirmed", "three_ds_authenticated",
    "prior_disputes_90d", "merchant_evidence",
)
BOOL_FIELDS = ("delivery_confirmed", "three_ds_authenticated")
INT_FIELDS = ("days_since_transaction", "prior_disputes_90d")
PLAYGROUND_ID = "playground"


def blank_case() -> Dict[str, str]:
    """A small clean case with every field the rules and the prompt read."""
    return {
        "dispute_id": PLAYGROUND_ID, "customer_id": "C-000", "amount_usd": "50", "merchant": "Example Shop",
        "category": "other", "days_since_transaction": "10", "customer_reason": "item_not_received",
        "customer_narrative": "", "delivery_confirmed": "False", "three_ds_authenticated": "True",
        "prior_disputes_90d": "0", "merchant_evidence": "none provided",
    }


def _number_text(v: float) -> str:
    return str(int(v)) if float(v).is_integer() else str(float(v))


def normalize_case(form: Mapping[str, Any]) -> Dict[str, str]:
    """Form values (numbers, booleans, text) as the strings the rules and the prompt read."""
    out: Dict[str, str] = {}
    for key, value in form.items():
        if isinstance(value, bool):
            out[key] = "True" if value else "False"
        elif isinstance(value, int):
            out[key] = str(value)
        elif isinstance(value, float):
            out[key] = _number_text(value)
        else:
            out[key] = str(value).strip()
    return out


def _as_float(v: Any, default: float = 0.0) -> float:
    try:
        return float(str(v).strip())
    except ValueError:
        return default


def case_form_values(case: Mapping[str, Any]) -> Dict[str, Any]:
    """A case as typed values for the form widgets."""
    out: Dict[str, Any] = {}
    for key in CASE_FIELDS:
        value = case.get(key, blank_case().get(key, ""))
        if key == "amount_usd":
            out[key] = _as_float(value)
        elif key in INT_FIELDS:
            out[key] = int(_as_float(value))
        elif key in BOOL_FIELDS:
            out[key] = str(value).strip().lower() in ("true", "1", "yes")
        else:
            out[key] = "" if value is None else str(value)
    return out


def validate_case(case: Mapping[str, Any]) -> List[str]:
    """Problems with a case, each naming the field. An empty list means the rules can run."""
    problems: List[str] = []
    amount = str(case.get("amount_usd", "")).strip()
    try:
        if float(amount) < 0:
            problems.append("amount_usd must not be negative")
    except ValueError:
        problems.append(f"amount_usd must be a number, got {amount!r}")
    for key in INT_FIELDS:
        text = str(case.get(key, "")).strip()
        try:
            if int(float(text)) < 0 or float(text) != int(float(text)):
                problems.append(f"{key} must be a whole number of zero or more, got {text!r}")
        except ValueError:
            problems.append(f"{key} must be a whole number, got {text!r}")
    for key in BOOL_FIELDS:
        if str(case.get(key, "")).strip().lower() not in ("true", "false"):
            problems.append(f"{key} must be True or False")
    if not str(case.get("customer_reason", "")).strip():
        problems.append("customer_reason must not be empty")
    return problems


def case_facts(case: Mapping[str, Any], judgment: Optional[Mapping[str, str]] = None) -> Dict[str, Any]:
    """The facts the rules read: the case plus the two judgment facts.

    A judgment fact that is not given gets the careful value (the one used when a quote cannot be checked).
    """
    facts: Dict[str, Any] = dict(case)
    judgment = dict(judgment or {})
    for name, allowed in JUDGMENT_FACTS.items():
        value = judgment.get(name, DOWNGRADE[name])
        if value not in allowed:
            raise ValueError(f"{name} must be one of {list(allowed)}, got {value!r}")
        facts[name] = value
    return facts


def trace_case(case: Mapping[str, Any], judgment: Optional[Mapping[str, str]], rules: RuleSet) -> RuleTrace:
    return explain(case_facts(case, judgment), rules)


# ---------------------------------------------------------------------------
# Data
# ---------------------------------------------------------------------------

def default_data_dir() -> Path:
    env = os.environ.get("DISPUTE_TRIAGE_DATA_DIR")
    return Path(env) if env else DEFAULT_RULES_PATH.parent


def _read_csv(path: Path) -> List[Dict[str, str]]:
    if not path.is_file():
        return []
    with open(path, encoding="utf-8", newline="") as f:
        return [dict(r) for r in csv.DictReader(f)]


def load_case_sets(data_dir: Optional[str] = None) -> Dict[str, List[Dict[str, str]]]:
    """The original cases and the holdout cases, with their labels."""
    base = Path(data_dir) if data_dir else default_data_dir()
    return {"original": _read_csv(base / "disputes.csv"),
            "holdout": _read_csv(base / "holdout" / "disputes_holdout.csv")}


def all_cases(data_dir: Optional[str] = None) -> List[Dict[str, str]]:
    sets = load_case_sets(data_dir)
    return sets["original"] + sets["holdout"]


def case_label(case: Mapping[str, Any]) -> str:
    return f"{case.get('dispute_id', '')} \u00b7 {case.get('customer_reason', '')} \u00b7 ${case.get('amount_usd', '')}"


def reason_options(cases: Iterable[Mapping[str, Any]], rules: RuleSet) -> List[str]:
    seen = {str(c.get("customer_reason", "")).strip() for c in cases} - {""}
    for rid in rules.order:
        for c in rules.rules[rid].conditions or []:
            if c["fact"] == "customer_reason" and c["op"] in ("eq", "ne"):
                seen.add(str(c["value"]))
    return sorted(seen)


# ---------------------------------------------------------------------------
# What if
# ---------------------------------------------------------------------------

def rule_facts(rules: RuleSet) -> List[str]:
    """Every fact the rules read, in the order they first appear."""
    names: List[str] = []
    for rid in rules.order:
        for c in rules.rules[rid].conditions or []:
            if str(c["fact"]) not in names:
                names.append(str(c["fact"]))
    return names


def data_fact_names(rules: RuleSet) -> List[str]:
    return [n for n in rule_facts(rules) if n not in JUDGMENT_FACTS]


def _is_bool_text(v: Any) -> bool:
    return str(v).strip().lower() in ("true", "false")


def flip_options(facts: Mapping[str, Any], rules: RuleSet) -> Dict[str, List[str]]:
    """For each fact the rules read, other values worth trying.

    Judgment facts offer their other allowed values. A number offers values on both sides of each limit
    the rules use. A text fact offers the values the rules compare it with (and True or False).
    """
    thresholds: Dict[str, List[float]] = {}
    texts: Dict[str, List[str]] = {}
    for rid in rules.order:
        for c in rules.rules[rid].conditions or []:
            name = str(c["fact"])
            if name in JUDGMENT_FACTS:
                continue
            values = c["value"] if isinstance(c["value"], list) else [c["value"]]
            if c["op"] in NUMBER_OPS:
                thresholds.setdefault(name, []).append(float(str(c["value"]).strip()))
            else:
                bucket = texts.setdefault(name, [])
                for v in values:
                    text = "True" if str(v).strip().lower() == "true" else "False" if str(v).strip().lower() == "false" else str(v)
                    if text not in bucket:
                        bucket.append(text)
                if any(_is_bool_text(v) for v in values):
                    for extra in ("True", "False"):
                        if extra not in bucket:
                            bucket.append(extra)
    out: Dict[str, List[str]] = {}
    for name in rule_facts(rules):
        if name not in facts:
            continue
        current = facts[name]
        if name in JUDGMENT_FACTS:
            options = [v for v in JUDGMENT_FACTS[name] if v != str(current).strip().lower()]
        elif name in thresholds:
            cands = set()
            for t in thresholds[name]:
                for v in (t - 1, t, t + 1):
                    if v >= 0:
                        cands.add(v)
            cur = _as_float(current, float("nan"))
            options = [_number_text(v) for v in sorted(cands) if v != cur]
        else:
            options = [v for v in texts.get(name, []) if v.lower() != str(current).strip().lower()]
        if options:
            out[name] = options
    return out


@dataclass
class WhatIf:
    changes: Dict[str, str]
    before: RuleTrace
    after: RuleTrace
    changed: bool


def what_if(facts: Mapping[str, Any], changes: Mapping[str, str], rules: RuleSet) -> WhatIf:
    """The trace of a case before and after changing some facts."""
    before = explain(dict(facts), rules)
    after = explain({**facts, **changes}, rules)
    return WhatIf(changes=dict(changes), before=before, after=after, changed=before.decision != after.decision)


@dataclass
class Flip:
    fact: str
    from_value: str
    to_value: str
    decision: str
    rule_id: str


def decision_flips(facts: Mapping[str, Any], rules: RuleSet) -> List[Flip]:
    """Every single change of one fact that gives a different decision."""
    before = decide(dict(facts), rules).decision
    flips: List[Flip] = []
    for name, values in flip_options(facts, rules).items():
        for value in values:
            try:
                after = decide({**facts, name: value}, rules)
            except PolicyConfigError:
                continue
            if after.decision != before:
                flips.append(Flip(name, str(facts[name]), value, after.decision, after.rule_id))
    return flips


# ---------------------------------------------------------------------------
# Policy explorer
# ---------------------------------------------------------------------------

_OPS = {"lt": "is less than", "lte": "is at most", "gt": "is more than", "gte": "is at least", "eq": "is",
        "ne": "is not", "in": "is one of", "not_in": "is not one of"}


def describe_condition(c: Mapping[str, Any]) -> str:
    value = c["value"]
    shown = ", ".join(str(v) for v in value) if isinstance(value, list) else str(value)
    return f"{c['fact']} {_OPS[c['op']]} {shown}"


@dataclass
class RuleCard:
    position: int
    id: str
    outcome: str
    description: str
    conditions: List[str]
    reads_judgment: List[str]


def rule_cards(rules: RuleSet) -> List[RuleCard]:
    cards = []
    for i, rid in enumerate(rules.order, start=1):
        rule = rules.rules[rid]
        conds = rule.conditions or []
        cards.append(RuleCard(
            position=i, id=rid, outcome=rule.outcome, description=rule.description,
            conditions=[describe_condition(c) for c in conds],
            reads_judgment=[str(c["fact"]) for c in conds if str(c["fact"]) in JUDGMENT_FACTS]))
    return cards


@dataclass
class Example:
    case: Dict[str, str]
    assumed: Dict[str, str]
    label_agrees: bool


def _judgment_combos() -> List[Dict[str, str]]:
    """Every combination of the judgment facts. The careful one comes first, then the fewest changes."""
    names = list(JUDGMENT_FACTS)
    combos = [dict(zip(names, values)) for values in itertools.product(*(JUDGMENT_FACTS[n] for n in names))]
    return sorted(combos, key=lambda c: sum(1 for n in names if c[n] != DOWNGRADE[n]))


def rule_examples(cases: Sequence[Mapping[str, str]], rules: RuleSet,
                  judgments: Optional[Mapping[str, Mapping[str, str]]] = None) -> Dict[str, Optional[Example]]:
    """For each rule, a case from the data that it decides, or None when no case reaches it.

    The judgment facts come from `judgments` (case id to values) when given, else every combination is tried,
    careful values first. A case whose label equals the rule outcome is preferred.
    """
    combos = _judgment_combos()
    out: Dict[str, Optional[Example]] = {}
    for rid in rules.order:
        outcome = rules.rules[rid].outcome
        fallback: Optional[Example] = None
        found: Optional[Example] = None
        for case in cases:
            known = (judgments or {}).get(str(case.get("dispute_id", "")))
            for combo in ([dict(known)] if known else combos):
                try:
                    hit = decide(case_facts(case, combo), rules)
                except (PolicyConfigError, ValueError):
                    continue
                if hit.rule_id != rid:
                    continue
                agrees = str(case.get("label", "")).strip() == outcome
                ex = Example(case=dict(case), assumed={n: combo.get(n, DOWNGRADE[n]) for n in JUDGMENT_FACTS},
                         label_agrees=agrees)
                if agrees:
                    found = ex
                elif fallback is None:
                    fallback = ex
                break
            if found:
                break
        out[rid] = found or fallback
    return out


def judgments_from_run(run: Run) -> Dict[str, Dict[str, str]]:
    """Case id to the judgment facts a run extracted, for presetting the playground."""
    out: Dict[str, Dict[str, str]] = {}
    for row in run.rows:
        try:
            raw = json.loads(row.get("extracted_facts") or "")
        except ValueError:
            continue
        if not isinstance(raw, dict):
            continue
        values = {n: str(raw[n].get("value")) for n in JUDGMENT_FACTS
                  if isinstance(raw.get(n), dict) and raw[n].get("value") in JUDGMENT_FACTS[n]}
        if len(values) == len(JUDGMENT_FACTS):
            out[str(row.get("dispute_id", ""))] = values
    return out


# ---------------------------------------------------------------------------
# Filters and chart clicks
# ---------------------------------------------------------------------------

FILTER_KEYS = ("decision", "label", "rule", "route", "match", "text")
_SEARCH_FIELDS = ("dispute_id", "merchant", "customer_narrative", "customer_reason", "category", "reason",
                  "merchant_evidence", "decision", "label")


def filter_rows(rows: Sequence[Mapping[str, Any]], decision: Optional[str] = None, label: Optional[str] = None,
                rule: Optional[str] = None, route: Optional[str] = None, match: Optional[str] = None,
                text: Optional[str] = None) -> List[Mapping[str, Any]]:
    """Rows that pass every filter that is set. An empty or None filter means all."""
    needle = (text or "").strip().lower()
    out = []
    for r in rows:
        if decision and predicted(dict(r)) != decision:
            continue
        if label and str(r.get("label", "")).strip() != label:
            continue
        if rule and row_rule(r) != rule:
            continue
        if route and row_route(r) != route:
            continue
        if match and row_match(r) != match:
            continue
        if needle and needle not in " ".join(str(r.get(k, "")) for k in _SEARCH_FIELDS).lower() \
                and needle not in row_rule(r).lower():
            continue
        out.append(r)
    return out


def filters_from_selection(chart: str, points: Sequence[Mapping[str, Any]]) -> Dict[str, str]:
    """The filter that a click on a chart means. chart is decisions, confusion, rules or compare."""
    if chart not in ("decisions", "confusion", "rules", "compare"):
        raise ValueError(f"unknown chart {chart!r}")
    if not points:
        return {}
    p = points[0]
    if chart == "decisions":
        return {"decision": str(p.get("x"))}
    if chart == "rules":
        return {"rule": str(p.get("x"))}
    if chart == "confusion":
        return {"label": str(p.get("y")), "decision": str(p.get("x"))}
    return {"a": str(p.get("y")), "b": str(p.get("x"))}


def selection_signature(points: Sequence[Mapping[str, Any]]) -> str:
    """A short text that changes when the selection changes, so a click is applied only once."""
    if not points:
        return ""
    keep = [{k: p.get(k) for k in ("x", "y", "curve_number", "point_index")} for p in points]
    return json.dumps(keep, sort_keys=True, default=str)


# ---------------------------------------------------------------------------
# One case from a run
# ---------------------------------------------------------------------------

@dataclass
class FactView:
    name: str
    value: str
    quote: Optional[str]
    source: Optional[str]
    status: str  # verified, rejected or none
    problem: str = ""


def extracted_views(extracted_json: Any, quote_problems: Any, case: Mapping[str, Any]) -> List[FactView]:
    """The judgment facts of one case with the result of the quote check, from the saved JSON."""
    try:
        raw = json.loads(extracted_json) if isinstance(extracted_json, str) and extracted_json.strip() else None
    except ValueError:
        raw = None
    if not isinstance(raw, dict):
        return []
    recorded = [p.strip() for p in str(quote_problems or "").split("; ") if p.strip()]
    views: List[FactView] = []
    for name in JUDGMENT_FACTS:
        item = raw.get(name)
        if not isinstance(item, dict):
            continue
        answer = FactAnswer(value=str(item.get("value", "")), quote=item.get("quote"), source=item.get("source"))
        problem = next((p for p in recorded if p.startswith(f"{name}:")), "") or _quote_problem(name, answer, dict(case))
        quote = answer.quote if isinstance(answer.quote, str) and answer.quote.strip() else None
        if problem:
            status = "rejected"
        elif quote:
            status = "verified"
        else:
            status = "none"
        views.append(FactView(name, answer.value, quote, answer.source, status, problem))
    return views


@dataclass
class CaseDetail:
    case_id: str
    facts: Dict[str, str]
    extracted: List[FactView]
    trace: Optional[RuleTrace]
    trace_error: str
    checker: Dict[str, Any]
    model: Dict[str, Any]


def case_detail(row: Mapping[str, Any], rules: RuleSet) -> CaseDetail:
    """Everything the case panel shows: facts, quotes with their check, the rule path and the checker result."""
    facts = {n: str(row.get(n, "")) for n in data_fact_names(rules)}
    extracted = extracted_views(row.get("extracted_facts"), row.get("quote_problems"), row)
    trace: Optional[RuleTrace] = None
    error = ""
    if len(extracted) < len(JUDGMENT_FACTS):
        error = "This row has no extracted facts, so the rule path cannot be rebuilt."
    else:
        try:
            trace = explain({**row, **{f.name: f.value for f in extracted}}, rules)
        except PolicyConfigError as e:
            error = str(e)
    return CaseDetail(
        case_id=str(row.get("dispute_id", "")), facts=facts, extracted=extracted, trace=trace, trace_error=error,
        checker={"rule_id": str(row.get("rule_id", "")), "rule_decision": str(row.get("rule_decision", "")),
                 "agrees": _truthy(row.get("checker_agrees", "")), "retried": _truthy(row.get("checker_retry", "")),
                 "route": str(row.get("route", ""))},
        model={"decision": str(row.get("decision", "")), "confidence": str(row.get("confidence", "")),
               "policy_clause": str(row.get("policy_clause", "")), "reason": str(row.get("reason", "")),
               "missing_info": str(row.get("missing_info", ""))})


# ---------------------------------------------------------------------------
# Finding and comparing runs
# ---------------------------------------------------------------------------

_SKIP_DIRS = {"tool_traces", "raw_replies", "quick_pack", "dashboard", "png", "node_modules", "__pycache__"}


def _is_export(path: str) -> bool:
    results = os.path.join(path, "results")
    return os.path.isdir(results) and any(n.startswith("run_id=") for n in os.listdir(results))


def find_export_dirs(path: str, max_depth: int = 5) -> List[str]:
    """Every export folder (one that holds results/run_id=...) at or under path."""
    found: List[str] = []

    def walk(folder: str, depth: int) -> None:
        if _is_export(folder):
            found.append(folder)
            return
        if depth >= max_depth:
            return
        try:
            names = sorted(os.listdir(folder))
        except OSError:
            return
        for name in names:
            sub = os.path.join(folder, name)
            if os.path.isdir(sub) and not name.startswith(".") and name not in _SKIP_DIRS:
                walk(sub, depth + 1)

    if path and os.path.isdir(path):
        walk(path, 0)
    return sorted(found)


def load_all_runs(paths: Sequence[str]) -> List[Run]:
    """Runs from every export folder under the given paths, oldest first."""
    runs: List[Run] = []
    seen = set()
    for p in paths:
        for export in find_export_dirs(p):
            for run in load_runs(export):
                if run.path not in seen:
                    seen.add(run.path)
                    runs.append(run)
    runs.sort(key=lambda r: (r.timestamp, r.run_id))
    return runs


def run_label(run: Run) -> str:
    return f"{run.run_id} \u00b7 {run.mode} \u00b7 {len(run.rows)} cases \u00b7 {run.model}"


@dataclass
class CasePair:
    dispute_id: str
    label: str
    a_decision: str
    b_decision: str
    differs: bool
    a_correct: Optional[bool]
    b_correct: Optional[bool]


@dataclass
class Comparison:
    run_a: Run
    run_b: Run
    pairs: List[CasePair] = field(default_factory=list)
    only_a: List[str] = field(default_factory=list)
    only_b: List[str] = field(default_factory=list)
    matrix: Dict[Tuple[str, str], int] = field(default_factory=dict)
    a_only_correct: int = 0
    b_only_correct: int = 0

    @property
    def n_both(self) -> int:
        return len(self.pairs)

    @property
    def n_differ(self) -> int:
        return sum(1 for p in self.pairs if p.differs)

    @property
    def n_same(self) -> int:
        return self.n_both - self.n_differ


def compare_runs(a: Run, b: Run) -> Comparison:
    """Pair the cases of two runs by id and find where the decisions differ."""
    b_by_id = {str(r.get("dispute_id", "")): r for r in b.rows}
    cmp = Comparison(run_a=a, run_b=b)
    seen = set()
    for ra in a.rows:
        cid = str(ra.get("dispute_id", ""))
        rb = b_by_id.get(cid)
        if rb is None:
            cmp.only_a.append(cid)
            continue
        seen.add(cid)
        label = str(ra.get("label", "") or rb.get("label", "")).strip()
        da, db = predicted(dict(ra)), predicted(dict(rb))
        ca = (da == label) if label else None
        cb = (db == label) if label else None
        cmp.pairs.append(CasePair(cid, label, da, db, da != db, ca, cb))
        if ca and cb is False:
            cmp.a_only_correct += 1
        if cb and ca is False:
            cmp.b_only_correct += 1
    cmp.only_b = [str(r.get("dispute_id", "")) for r in b.rows if str(r.get("dispute_id", "")) not in seen]
    cmp.matrix = dict(Counter((p.a_decision, p.b_decision) for p in cmp.pairs))
    return cmp


# ---------------------------------------------------------------------------
# Quotes inside a text
# ---------------------------------------------------------------------------

def highlight_quotes(text: str, quotes: Iterable[Optional[str]]) -> str:
    """The text as safe HTML with each quote wrapped in <mark class="q">. A quote that is not in the text is ignored.

    Matching ignores case and runs of spaces, like the quote check in facts.py.
    """
    spans: List[Tuple[int, int]] = []
    for q in quotes:
        words = (q or "").split()
        if not words:
            continue
        m = re.search(r"\s+".join(re.escape(w) for w in words), text, re.IGNORECASE)
        if m:
            spans.append((m.start(), m.end()))
    spans.sort()
    merged: List[List[int]] = []
    for s, e in spans:
        if merged and s <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], e)
        else:
            merged.append([s, e])
    out, pos = [], 0
    for s, e in merged:
        out.append(html.escape(text[pos:s]))
        out.append('<mark class="q">' + html.escape(text[s:e]) + "</mark>")
        pos = e
    out.append(html.escape(text[pos:]))
    return "".join(out)
