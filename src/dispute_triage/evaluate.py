"""Score results against the label column and write a Markdown report."""
from __future__ import annotations

import csv
import math
from collections import Counter
from typing import Any, Dict, Iterable, List, Optional, Sequence

from dispute_triage.schema import DECISIONS

INVALID = "(invalid)"


def _truthy(v: Any) -> bool:
    return str(v).strip().lower() in {"true", "1", "yes"}


def _num(v: Any) -> Optional[float]:
    if v is None or isinstance(v, bool) or str(v).strip() == "":
        return None
    try:
        out = float(v)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def _label(row: Dict[str, Any]) -> str:
    """The label of a row as text. A missing or None label is empty."""
    v = row.get("label")
    return "" if v is None else str(v).strip()


def load_results(path: str) -> List[Dict[str, str]]:
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def select_rows(
    rows: Sequence[Dict[str, Any]], limit: Optional[int] = None, only: Optional[str] = None
) -> List[Dict[str, Any]]:
    out = list(rows)
    if only:
        keep = {x.strip() for x in only.split(",") if x.strip()}
        out = [r for r in out if r.get("dispute_id") in keep]
    if limit:
        out = out[:limit]
    return out


def predicted(row: Dict[str, Any]) -> str:
    """The decision to score. A row with invalid output counts as wrong, not as its fallback."""
    if "valid_json" in row and not _truthy(row["valid_json"]):
        return INVALID
    v = row.get("decision")
    return "" if v is None else str(v)


def percentile(values: Sequence[float], pct: float) -> Optional[float]:
    """Nearest-rank percentile."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, math.ceil(pct * len(ordered)))
    return ordered[min(rank, len(ordered)) - 1]


def compute_metrics(rows: Sequence[Dict[str, Any]], review_threshold: float = 0.7) -> Dict[str, Any]:
    """Metrics for a list of result rows. Works on typed rows or rows read back from CSV."""
    n_rows = len(rows)
    rows = [dict(r, label=_label(r)) for r in rows]
    labeled = [r for r in rows if r["label"]]
    correct = sum(predicted(r) == r["label"] for r in labeled)

    ordered_labels = [d for d in DECISIONS if d in {r["label"] for r in labeled} | {predicted(r) for r in labeled}]
    extra = sorted(({r["label"] for r in labeled} | {predicted(r) for r in labeled}) - set(DECISIONS))
    labels = ordered_labels + extra

    confusion: Counter = Counter((r["label"], predicted(r)) for r in labeled)
    per_class = []
    for lab in labels:
        support = sum(1 for r in labeled if r["label"] == lab)
        tp = confusion[(lab, lab)]
        predicted_n = sum(1 for r in labeled if predicted(r) == lab)
        per_class.append({
            "label": lab,
            "support": support,
            "correct": tp,
            "recall": (tp / support) if support else None,
            "precision": (tp / predicted_n) if predicted_n else None,
        })

    valid_flags = [_truthy(r["valid_json"]) for r in rows if "valid_json" in r]
    costs = [c for c in (_num(r.get("cost_usd")) for r in rows) if c is not None]
    latencies = [v for v in (_num(r.get("latency_ms")) for r in rows) if v is not None and v > 0]
    in_tok = sum(int(_num(r.get("input_tokens")) or 0) for r in rows)
    out_tok = sum(int(_num(r.get("output_tokens")) or 0) for r in rows)

    mismatches = [r for r in labeled if predicted(r) != r["label"]]
    confident_errors = [
        r for r in mismatches
        if _truthy(r.get("valid_json", "true")) and (_num(r.get("confidence")) or 0.0) >= review_threshold
    ]
    return {
        "review_threshold": review_threshold,
        "confident_errors": confident_errors,
        "n_confident_errors": len(confident_errors),
        "n_rows": n_rows,
        "n_labeled": len(labeled),
        "correct": correct,
        "accuracy": (correct / len(labeled)) if labeled else None,
        "n_valid": sum(valid_flags),
        "n_invalid": len(valid_flags) - sum(valid_flags),
        "valid_rate": (sum(valid_flags) / len(valid_flags)) if valid_flags else None,
        "n_repaired": sum(_truthy(r.get("repaired", "")) for r in rows),
        "input_tokens": in_tok,
        "output_tokens": out_tok,
        "cost_total": sum(costs) if costs else None,
        "cost_rows": len(costs),
        "cost_per_case": (sum(costs) / len(costs)) if costs else None,
        "latency_mean_ms": (sum(latencies) / len(latencies)) if latencies else None,
        "latency_p50_ms": percentile(latencies, 0.50),
        "latency_p95_ms": percentile(latencies, 0.95),
        "labels": labels,
        "confusion": {f"{a}|{b}": n for (a, b), n in confusion.items()},
        "per_class": per_class,
        "decision_mix": dict(Counter(str(r.get("decision", "")) for r in rows)),
        "mismatches": mismatches,
        "backends": sorted({str(r.get("backend", "")) for r in rows if r.get("backend")}),
        "model_ids": sorted({str(r.get("model_id", "")) for r in rows if r.get("model_id")}),
        "tools": tool_usage_stats(rows),
        "uncached_input_tokens": sum(int(_num(r.get("uncached_input_tokens")) or 0) for r in rows),
        "cache_read_tokens": sum(int(_num(r.get("cache_read_tokens")) or 0) for r in rows),
        "cache_write_tokens": sum(int(_num(r.get("cache_write_tokens")) or 0) for r in rows),
        "has_cache_columns": any("cache_read_tokens" in r for r in rows),
        "checker": checker_stats(rows),
    }


def checker_stats(rows: Sequence[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """How the policy checker did. None when no row was checked (old results or --no-checker).

    A caught error is a wrong model decision that the checker sent to a person. A false alarm is a right
    model decision sent to a person. A missed error is a wrong decision the checker accepted.
    """
    checked = [r for r in rows if str(r.get("checker_agrees", "")).strip()]
    if not checked:
        return None
    agrees = [r for r in checked if _truthy(r["checker_agrees"])]
    retried = [r for r in checked if _truthy(r.get("checker_retry"))]
    labeled = [r for r in checked if _label(r)]
    to_person = [r for r in labeled if str(r.get("route", "")).strip() == "human_review"]
    accepted = [r for r in labeled if str(r.get("route", "")).strip() == "accept"]
    return {
        "rows": len(checked),
        "agreed": len(agrees),
        "agree_rate": len(agrees) / len(checked),
        "first_pass_disagreements": len(retried),
        "retries_resolved": sum(1 for r in retried if _truthy(r["checker_agrees"])),
        "still_disagree": sum(1 for r in retried if not _truthy(r["checker_agrees"])),
        "errors": sum(1 for r in checked if not _truthy(r["checker_agrees"]) and not _truthy(r.get("checker_retry"))),
        "quote_problems": sum(1 for r in checked if str(r.get("quote_problems", "") or "").strip()),
        "routes": dict(Counter(str(r.get("route", "")) for r in checked)),
        "caught_errors": sum(1 for r in to_person if predicted(r) != r["label"]),
        "false_alarms": sum(1 for r in to_person if predicted(r) == r["label"]),
        "missed_errors": sum(1 for r in accepted if predicted(r) != r["label"]),
        "labeled": len(labeled),
    }


def checker_section(m: Dict[str, Any]) -> List[str]:
    c = m.get("checker")
    if not c:
        return []
    lines = [
        "## Checker",
        "",
        "After the model decided, it extracted two judgment facts from the texts (quotes checked by code) and "
        "the policy rules in data/policy_rules.yaml decided the case too. On a disagreement the model got one "
        "retry that showed the rule result. If it still disagreed, the case went to a person with the model's "
        "own decision kept.",
        "",
        "| Metric | Value |",
        "| --- | --- |",
        f"| Rows checked | {c['rows']} |",
        f"| Final agreement with the rules | {c['agreed']}/{c['rows']} = {_pct(c['agree_rate'])} |",
        f"| Disagreements on the first pass (one retry each) | {c['first_pass_disagreements']} |",
        f"| Retries that resolved the disagreement | {c['retries_resolved']} |",
        f"| Still disagreeing after the retry (sent to a person) | {c['still_disagree']} |",
        f"| Rows the checker could not run on (sent to a person) | {c['errors']} |",
        f"| Rows with a quote problem | {c['quote_problems']} |",
        "| Routes | " + ", ".join(f"{k} {v}" for k, v in sorted(c["routes"].items())) + " |",
    ]
    if c["labeled"]:
        lines += [
            f"| Wrong model decisions caught (sent to a person) | {c['caught_errors']} |",
            f"| Right model decisions sent to a person (false alarms) | {c['false_alarms']} |",
            f"| Wrong model decisions accepted (missed) | {c['missed_errors']} |",
        ]
    lines += ["", "The checker only knows the written rules. On labels made by the same rules it agrees "
              "by design, so the hand-labeled holdout set is the fairer test.", ""]
    return lines


def _pct(v: Optional[float]) -> str:
    return "n/a" if v is None else f"{v:.0%}"


def _usd(v: Optional[float]) -> str:
    return "n/a" if v is None else f"${v:.4f}"


def _ms(v: Optional[float]) -> str:
    return "n/a" if v is None else f"{v:,.0f} ms"


def _cell(text: Any) -> str:
    return str(text).replace("|", "/").replace("\n", " ")


def tool_usage_stats(rows: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """How the model used the lookup tools. Rows from --no-tools runs are single_shot."""
    modes = sorted({str(r.get("tools_mode") or "single_shot") for r in rows})
    calls = [int(_num(r.get("tool_calls")) or 0) for r in rows]
    freq: Dict[str, int] = {}
    for r in rows:
        for t in str(r.get("tools_used") or "").split(";"):
            t = t.strip()
            if t:
                freq[t] = freq.get(t, 0) + 1
    used_any = sum(1 for c in calls if c > 0)
    return {
        "modes": modes,
        "tool_calls_total": sum(calls),
        "tool_calls_mean": (sum(calls) / len(calls)) if calls else None,
        "tool_calls_max": max(calls) if calls else 0,
        "cases_with_tools": used_any,
        "cap_hits": sum(1 for r in rows if _truthy(r.get("tool_cap_hit"))),
        "tool_frequency": freq,
    }


def tool_usage_section(m: Dict[str, Any]) -> List[str]:
    t = m.get("tools") or {}
    lines = ["## Tool usage", ""]
    if "agent" not in t.get("modes", []):
        lines += [
            "This run used single-shot mode (--no-tools): the full case was in the prompt and the model "
            "called no lookup tools. Run again without --no-tools to let the model fetch the facts itself.",
            "",
        ]
        return lines
    n = m["n_rows"]
    mean = t.get("tool_calls_mean")
    lines += [
        "Agent mode: each case gave the model only the dispute id, the transaction id, the customer id, "
        "the merchant id and the customer's claim. The model called lookup tools to get the facts. "
        "Tool data is synthetic.",
        "",
        "| Metric | Value |",
        "| --- | --- |",
        f"| Lookup tool calls, total | {t.get('tool_calls_total', 0)} |",
        f"| Lookup tool calls per case, mean | {'n/a' if mean is None else f'{mean:.2f}'} |",
        f"| Lookup tool calls per case, max | {t.get('tool_calls_max', 0)} |",
        f"| Cases that used at least one tool | {t.get('cases_with_tools', 0)}/{n} |",
        f"| Cases that hit the tool turn limit | {t.get('cap_hits', 0)} |",
        "",
    ]
    freq = t.get("tool_frequency") or {}
    if freq:
        lines += ["| Tool | Cases that used it |", "| --- | --- |"]
        for name, c in sorted(freq.items(), key=lambda kv: (-kv[1], kv[0])):
            lines.append(f"| {name} | {c} |")
        lines.append("")
    lines += [
        "Tokens and cost are summed over every model turn in a case, including the turns that asked for a tool. "
        "Compare with a --no-tools run of the same cases to see what the tool loop adds.",
        "",
    ]
    return lines


def confident_errors_section(m: Dict[str, Any]) -> List[str]:
    if not m["n_labeled"]:
        return []
    thr = m.get("review_threshold", 0.7)
    ce = m.get("confident_errors") or []
    lines = ["## Confident errors", "",
             f"Wrong decisions that the model gave with confidence {thr:g} or higher. These skip the review queue, "
             "because the queue only flags low confidence or invalid output.", "",
             f"Confident errors: {len(ce)} of {len(m['mismatches'])} mismatches ({m['n_labeled']} labeled cases).", ""]
    if ce:
        lines += ["| Dispute | Label | Model | Confidence | Clause |", "| --- | --- | --- | --- | --- |"]
        for r in ce:
            lines.append(f"| {r.get('dispute_id', '')} | {r['label']} | {predicted(r)} | {r.get('confidence', '')} | "
                         f"{_cell(r.get('policy_clause', ''))} |")
        lines.append("")
    return lines


def render_report(m: Dict[str, Any], run_id: str = "") -> str:
    lines: List[str] = ["# Dispute triage eval report", ""]
    is_mock = "mock" in m["backends"]
    if is_mock:
        lines += [
            "> **MOCK RUN.** These results come from a simple rule script, not from Amazon Ergo. "
            "They only prove the file plumbing works. Do not quote them as model results.",
            "",
        ]
    if run_id:
        lines += [f"Run id: {run_id}", ""]
    lines += [f"Backend: {', '.join(m['backends']) or 'unknown'}  ", f"Model: {', '.join(m['model_ids']) or 'unknown'}", ""]

    lines += ["## Summary", "", "| Metric | Value |", "| --- | --- |"]
    lines += [f"| Rows | {m['n_rows']} |", f"| Labeled rows scored | {m['n_labeled']} |"]
    if m["accuracy"] is not None:
        lines.append(f"| Exact-match accuracy | {m['correct']}/{m['n_labeled']} = {_pct(m['accuracy'])} |")
    if m["valid_rate"] is not None:
        lines.append(f"| Valid JSON after at most one repair | {m['n_valid']}/{m['n_rows']} = {_pct(m['valid_rate'])} |")
        lines.append(f"| Rows that needed the repair retry | {m['n_repaired']} |")
    lines += [
        f"| Input tokens | {m['input_tokens']:,} |",
    ] + ([f"| Input tokens not cached | {m.get('uncached_input_tokens', 0):,} |",
          f"| Input tokens read from cache | {m.get('cache_read_tokens', 0):,} |",
          f"| Input tokens written to cache | {m.get('cache_write_tokens', 0):,} |"] if m.get("has_cache_columns") else []) + [
        f"| Output tokens | {m['output_tokens']:,} |",
        f"| Cost at list price | {_usd(m['cost_total'])} |",
        f"| Cost per case | {_usd(m['cost_per_case'])} |",
        f"| Latency mean / p50 / p95 | {_ms(m['latency_mean_ms'])} / {_ms(m['latency_p50_ms'])} / {_ms(m['latency_p95_ms'])} |",
        "",
        "Accuracy counts a row as wrong if its output was invalid. Cost includes the repair retry.",
        "",
    ]

    lines += ["## Decision mix", "", "| Decision | Count |", "| --- | --- |"]
    for d, n in sorted(m["decision_mix"].items(), key=lambda kv: (-kv[1], kv[0])):
        lines.append(f"| {d} | {n} |")
    lines.append("")

    lines += tool_usage_section(m)
    lines += checker_section(m)
    lines += confident_errors_section(m)

    if m["n_labeled"]:
        lines += ["## Per class", "", "| Label | Rows | Correct | Recall | Precision |", "| --- | --- | --- | --- | --- |"]
        for c in m["per_class"]:
            lines.append(
                f"| {c['label']} | {c['support']} | {c['correct']} | {_pct(c['recall'])} | {_pct(c['precision'])} |"
            )
        lines.append("")

        labels = m["labels"]
        lines += [
            "## Confusion matrix",
            "",
            "Rows are the label. Columns are the model decision.",
            "",
            "| label \\ model | " + " | ".join(labels) + " |",
            "| --- |" + " --- |" * len(labels),
        ]
        for a in labels:
            cells = [str(m["confusion"].get(f"{a}|{b}", 0)) for b in labels]
            lines.append(f"| **{a}** | " + " | ".join(cells) + " |")
        lines.append("")

        if m["mismatches"]:
            lines += ["## Mismatches", "", "| Dispute | Label | Model | Clause | Reason |", "| --- | --- | --- | --- | --- |"]
            for r in m["mismatches"]:
                lines.append(
                    f"| {r.get('dispute_id', '')} | {r['label']} | {predicted(r)} | "
                    f"{_cell(r.get('policy_clause', ''))} | {_cell(str(r.get('reason', ''))[:100])} |"
                )
            lines.append("")
    else:
        lines += ["No labeled rows, so there is no accuracy to report.", ""]

    lines += [
        "## Notes",
        "",
        "- Labels come from a rule checker (see src/dispute_triage/labels.py). They are only as good as that checker.",
        "- Cost uses the list prices in src/dispute_triage/pricing.py. Check your own bill after a run.",
        "- Input tokens is the full input: usage.inputTokens + cacheReadInputTokens + cacheWriteInputTokens. "
        "With prompt caching, Bedrock reports only the non-cached part in inputTokens "
        "(https://docs.aws.amazon.com/bedrock/latest/userguide/prompt-caching.html).",
        "- Cost prices uncached input, cache reads and cache writes at the separate Ergo rates on the "
        "Ergo-1.0 model card (US profile: $1.10, $0.033 and $1.375 per 1M tokens).",

        "",
    ]
    return "\n".join(lines)
