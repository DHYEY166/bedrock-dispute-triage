"""HTML pieces for the app. Each function returns one line of HTML, so Markdown never breaks it.

All text that comes from data is escaped. The dollar sign is escaped too, so Markdown math does not read it.
"""
from __future__ import annotations

import html
from typing import Any, Dict, List, Mapping, Optional, Sequence

from dispute_triage import theme, ui_core
from dispute_triage.dashboard import Run
from dispute_triage.dashboard_html import kpi_cards
from dispute_triage.policy_engine import RuleStep, RuleTrace
from dispute_triage.ui_core import CaseDetail, FactView, highlight_quotes


def esc(value: Any) -> str:
    return html.escape(str(value)).replace("$", "&#36;")


def pill(text: str, kind: str = "neutral") -> str:
    return f'<span class="pill {kind}">{esc(text)}</span>'


def decision_pill(decision: str) -> str:
    if not str(decision).strip():
        return pill("none")
    color = theme.decision_color(decision)
    r, g, b = (round(c * 255) for c in theme.hex_to_rgb(color))
    return f'<span class="pill" style="background:rgba({r},{g},{b},.10);color:{color}">{esc(decision)}</span>'


def page_head(title: str, sub: str) -> str:
    return f'<div class="page-head"><h1>{esc(title)}</h1><p>{esc(sub)}</p></div>'


def banner(text: str, kind: str = "") -> str:
    return f'<div class="banner {kind}">{esc(text)}</div>'


def meta_grid(items: Sequence[Sequence[Any]]) -> str:
    cells = "".join(f'<div><dt>{esc(k)}</dt><dd{" class=mono" if mono else ""}>{esc(v)}</dd></div>'
                    for k, v, mono in items)
    return f'<dl class="meta">{cells}</dl>'


def run_header(run: Run) -> str:
    return meta_grid([("Run id", run.run_id, True), ("Model", run.model, False),
                      ("Region", run.region or "Not recorded", False), ("Date", run.when, False),
                      ("Mode", run.mode, False), ("Backend", run.backend, False)])


MOCK_TEXT = ("MOCK RUN. These results come from a simple rule script, not from Amazon Ergo. They only show that "
             "the pipeline works. Do not quote them as model results.")


def kpis(run: Run) -> str:
    return kpi_cards(run)


# ---------------------------------------------------------------------------
# The rule trace
# ---------------------------------------------------------------------------

_GLYPH = {"pass": "\u2713", "fail": "\u2715", "skip": "\u2013"}
_STATE_TEXT = {"pass": "Matched", "fail": "Not matched", "skip": "Not needed"}


def _condition_li(c: Any) -> str:
    text = ui_core.describe_condition({"fact": c.fact, "op": c.op, "value": c.value})
    glyph = _GLYPH["pass" if c.holds else "fail"]
    return (f'<li class="{"ok" if c.holds else "no"}"><span class="g">{glyph}</span>'
            f'<span>{esc(text)}</span><span class="act">actual {esc(c.actual)}</span></li>')


def _step(step: RuleStep, compact: bool) -> str:
    cls = f"step {step.state}" + (" deciding" if step.deciding else "")
    state = _STATE_TEXT[step.state]
    if step.deciding:
        state = "Matched, decides the case"
    elif step.state == "skip":
        state = "Not needed, would also match" if step.would_match else "Not needed"
    head = (f'<div class="step-h"><span class="rid">{esc(step.rule_id)}</span>{decision_pill(step.outcome)}'
            f'<span class="state">{esc(state)}</span></div>')
    body = ""
    if not compact:
        body += f'<p class="step-d">{esc(step.description)}</p>'
        if step.state != "skip":
            if step.conditions:
                body += '<ul class="conds">' + "".join(_condition_li(c) for c in step.conditions) + "</ul>"
            else:
                body += '<p class="step-d">No conditions. This rule matches when nothing before it did.</p>'
    return (f'<div class="{cls}"><div class="dot">{_GLYPH[step.state]}</div>'
            f'<div class="step-card">{head}{body}</div></div>')


def trace_html(trace: RuleTrace, compact: bool = False) -> str:
    """The vertical step trace: each rule in order with pass, fail or skip. The deciding rule is highlighted."""
    return '<div class="trace">' + "".join(_step(s, compact) for s in trace.steps) + "</div>"


def verdict_html(trace: RuleTrace) -> str:
    step = next(s for s in trace.steps if s.deciding)
    return (f'<div class="verdict" data-decision="{esc(trace.decision)}" data-rule="{esc(trace.rule_id)}">'
            f'<div><div class="v-l">Rules decide</div><div class="v-d">{decision_pill(trace.decision)}</div></div>'
            f'<div class="v-r">Rule <b>{esc(trace.rule_id)}</b> is the first one that matches. {esc(step.description)}</div></div>')


def strip_html(trace: RuleTrace) -> str:
    chips = "".join(f'<span class="rchip {s.state}{" deciding" if s.deciding else ""}">{esc(s.rule_id)}</span>'
                    for s in trace.steps)
    return f'<div class="strip">{chips}</div>'


def whatif_html(w: "ui_core.WhatIf") -> str:
    changes = ", ".join(f"{k} = {v}" for k, v in w.changes.items())
    if w.changed:
        title = (f'Setting {esc(changes)} changes the decision from {esc(w.before.decision)} ({esc(w.before.rule_id)}) '
                 f'to {esc(w.after.decision)} ({esc(w.after.rule_id)}).')
    else:
        title = (f'Setting {esc(changes)} keeps the decision at {esc(w.before.decision)}'
                 + (f' (now decided by {esc(w.after.rule_id)}).' if w.after.rule_id != w.before.rule_id else "."))
    return (f'<div class="whatif" data-changed="{"true" if w.changed else "false"}" '
            f'data-before="{esc(w.before.decision)}" data-after="{esc(w.after.decision)}">'
            f'<p class="w-t">{title}</p>{strip_html(w.after)}</div>')


def flips_html(flips: Sequence["ui_core.Flip"]) -> str:
    if not flips:
        return '<p class="muted">No single change flips this decision.</p>'
    items = "".join(f'<li><span class="mono">{esc(f.fact)}</span> from {esc(f.from_value)} to {esc(f.to_value)} gives '
                    f'{decision_pill(f.decision)} <span class="muted">({esc(f.rule_id)})</span></li>' for f in flips)
    return f'<ul class="flips">{items}</ul>'


# ---------------------------------------------------------------------------
# One case
# ---------------------------------------------------------------------------

def _fact_card(f: FactView) -> str:
    kind = {"verified": "ok", "rejected": "bad", "none": "neutral"}[f.status]
    text = {"verified": "Quote verified", "rejected": "Quote rejected", "none": "No quote needed"}[f.status]
    quote = (f'<p class="fq">"{esc(f.quote)}" from {esc(f.source or "unknown")}</p>' if f.quote else "")
    problem = f'<p class="fe">{esc(f.problem)}</p>' if f.problem else ""
    return (f'<div class="fact"><div class="fh"><span class="fn">{esc(f.name)}</span>{pill(f.value, "accent")}'
            f'{pill(text, kind)}</div>{quote}{problem}</div>')


def facts_cards(views: Sequence[FactView]) -> str:
    return "".join(_fact_card(f) for f in views) or '<p class="muted">No extracted facts for this case.</p>'


def case_panel(row: Mapping[str, Any], detail: CaseDetail) -> str:
    verified = [f for f in detail.extracted if f.status == "verified"]
    narrative = highlight_quotes(str(row.get("customer_narrative", "")),
                                 [f.quote for f in verified if f.source == "customer_narrative"])
    evidence = highlight_quotes(str(row.get("merchant_evidence", "")),
                                [f.quote for f in verified if f.source == "merchant_evidence"])
    facts = "".join(f"<dt>{esc(k)}</dt><dd>{esc(v)}</dd>" for k, v in detail.facts.items())
    c, m = detail.checker, detail.model
    if c["route"] == "accept":
        route = pill("Accepted", "ok")
    elif c["route"] == "human_review":
        route = pill("Sent to a person", "warn")
    else:
        route = pill("No checker data")
    rule_path = trace_html(detail.trace, compact=True) if detail.trace else f'<p class="muted">{esc(detail.trace_error)}</p>'
    checker = (f'<p>Rules said {decision_pill(c["rule_decision"])} by <span class="mono">{esc(c["rule_id"] or "n/a")}</span>. '
               f'Model {"agreed" if c["agrees"] else "did not agree"}'
               f'{", retried once" if c["retried"] else ""}. {route}</p>') if c["rule_id"] else \
        '<p class="muted">This run has no checker data for the case.</p>'
    model = (f'<p>{decision_pill(m["decision"])} <span class="muted">confidence {esc(m["confidence"] or "n/a")}, '
             f'clause {esc(m["policy_clause"] or "n/a")}</span></p><p>{esc(m["reason"])}</p>')
    return (
        '<div class="detail-grid">'
        f'<div><h4>Facts</h4><dl class="kv">{facts}</dl><h4>Customer narrative</h4><p>{narrative}</p>'
        f'<h4>Merchant evidence</h4><p>{evidence}</p></div>'
        f'<div><h4>Extracted facts</h4>{facts_cards(detail.extracted)}<h4>Model</h4>{model}</div>'
        f'<div><h4>Rule path</h4>{rule_path}<h4>Checker</h4>{checker}</div></div>')


# ---------------------------------------------------------------------------
# Live mode
# ---------------------------------------------------------------------------

def setup_html(message: str, region: str) -> str:
    return (f'<div class="setup"><b>Live mode needs AWS</b><p class="muted" style="margin:4px 0 0">{esc(message)}</p><ol>'
            f'<li>Sign in: <code>aws login --profile YOUR_PROFILE</code></li>'
            f'<li>Pick the profile: <code>export AWS_PROFILE=YOUR_PROFILE</code></li>'
            f'<li>Check it: <code>aws sts get-caller-identity</code></li>'
            f'<li>Start the app again from the same terminal: <code>dispute-triage app</code></li></ol>'
            f'<p class="muted" style="margin:8px 0 0">The Region is {esc(region)}. The model is Amazon Ergo '
            f'(us.amazon.ergo-1.0). Each run is a few model calls at list price.</p></div>')


def _usd(v: Optional[float]) -> str:
    return "n/a" if v is None else f"${v:.5f}".replace("$", "&#36;")


def live_html(res: Any, case: Mapping[str, Any]) -> str:
    verified = [f for f in res.extracted if f.status == "verified"]
    narrative = highlight_quotes(str(case.get("customer_narrative", "")),
                                 [f.quote for f in verified if f.source == "customer_narrative"])
    evidence = highlight_quotes(str(case.get("merchant_evidence", "")),
                                [f.quote for f in verified if f.source == "merchant_evidence"])
    parts = ['<div class="live-result">']
    if res.backend_name == "mock":
        parts.append(banner("MOCK backend. This reply comes from an offline script, not from Amazon Ergo."))
    parts.append('<h4>Ergo decision</h4><div class="live-row">'
                 f'{decision_pill(res.first_decision)}<span class="muted">first answer, confidence '
                 f'{"n/a" if res.confidence is None else f"{res.confidence:.2f}"}</span></div>'
                 f'<p>{esc(res.reason)}</p>')
    parts.append(f'<h4>Customer narrative</h4><div class="live-text">{narrative or "(empty)"}</div>')
    parts.append(f'<h4>Merchant evidence</h4><div class="live-text">{evidence or "(empty)"}</div>')
    parts.append(f'<h4>Extracted facts and quote check</h4>{facts_cards(res.extracted)}')
    parts.append('<h4>Rules and checker</h4>')
    if res.trace is not None:
        parts.append(trace_html(res.trace, compact=True))
    if res.rule_id:
        parts.append(f'<div class="live-row">Rules say {decision_pill(res.rule_decision)} '
                     f'<span class="mono">{esc(res.rule_id)}</span> ')
        parts.append(pill("Model agrees", "ok") if res.agrees else pill("Model disagrees", "warn"))
        parts.append("</div>")
    if res.retried:
        outcome = f" It answered {esc(res.retry_decision)}." if res.retry_decision else " The retry gave no valid answer."
        parts.append(f'<p>The checker asked for one retry.{outcome}</p>')
    final = pill("Accepted", "ok") if res.route == "accept" else pill("Sent to a person", "warn")
    parts.append(f'<div class="live-row" data-route="{esc(res.route)}"><b>Final</b> {decision_pill(res.decision)} {final}</div>')
    if res.error:
        parts.append(f'<p class="fe" style="color:{theme.DANGER}">{esc(res.error)}</p>')
    parts.append("</div>")
    parts.append('<div class="live-cost">'
                 f'<div><b>Cost</b><span>{_usd(res.cost_usd)}</span></div>'
                 f'<div><b>Latency</b><span>{res.latency_ms:,.0f} ms</span></div>'
                 f'<div><b>Tokens in</b><span>{res.input_tokens:,}</span></div>'
                 f'<div><b>Tokens out</b><span>{res.output_tokens:,}</span></div>'
                 f'<div><b>Model</b><span class="model-id">{esc(res.model_id).replace("-", "&#8209;")}</span></div></div>')
    return "".join(parts)


# ---------------------------------------------------------------------------
# Policy explorer and compare
# ---------------------------------------------------------------------------

def order_strip(ids: Sequence[str]) -> str:
    inner = '<span class="arrow">\u2192</span>'.join(f'<span class="rchip">{esc(i)}</span>' for i in ids)
    return f'<div class="order">{inner}</div>'


def conditions_list(conditions: Sequence[str]) -> str:
    if not conditions:
        return '<p class="muted">No conditions. This rule is the default and matches when nothing before it did.</p>'
    return '<ul class="cond-list">' + "".join(f"<li>{esc(c)}</li>" for c in conditions) + "</ul>"


def example_html(ex: "ui_core.Example", rule_outcome: str) -> str:
    c = ex.case
    assumed = ", ".join(f"{k} = {v}" for k, v in ex.assumed.items())
    label = f'Label {decision_pill(c.get("label", ""))}' if c.get("label") else ""
    return (f'<div class="example"><div class="eh"><span class="mono">{esc(c.get("dispute_id", ""))}</span>'
            f'{label}<span class="muted">&#36;{esc(c.get("amount_usd", ""))} at {esc(c.get("merchant", ""))}, '
            f'{esc(c.get("days_since_transaction", ""))} days, {esc(c.get("prior_disputes_90d", ""))} prior disputes, '
            f'reason {esc(c.get("customer_reason", ""))}</span></div>'
            f'<p style="margin:0 0 4px">{esc(c.get("customer_narrative", ""))}</p>'
            f'<p class="muted" style="margin:0;font-size:12.5px">Evidence: {esc(c.get("merchant_evidence", ""))}. '
            f'Judgment facts assumed: {esc(assumed)}.</p></div>')


def tiles(items: Sequence[Sequence[str]]) -> str:
    return '<div class="tiles">' + "".join(
        f'<div class="tile {kind}"><b>{esc(label)}</b><span>{esc(value)}</span></div>' for label, value, kind in items) + "</div>"


def compare_summary(cmp: "ui_core.Comparison") -> str:
    inner = tiles([("Cases in both", str(cmp.n_both), ""), ("Same decision", str(cmp.n_same), "good"),
                   ("Differ", str(cmp.n_differ), "bad" if cmp.n_differ else ""),
                   ("Only in A", str(len(cmp.only_a)), ""), ("Only in B", str(len(cmp.only_b)), "")])
    return f'<div class="cmp-summary" data-both="{cmp.n_both}" data-differ="{cmp.n_differ}">{inner}</div>'


def _fmt(v: Any, kind: str) -> str:
    if v is None:
        return "n/a"
    if kind == "pct":
        return f"{v:.1%}"
    if kind == "usd":
        return f"&#36;{v:.4f}"
    if kind == "ms":
        return f"{v:,.0f} ms"
    return str(v)


def side_by_side(a: Run, b: Run) -> str:
    rows = [("Cases", "n", "int", 0), ("Accuracy", "accuracy", "pct", 1), ("JSON validity", "valid_rate", "pct", 1),
            ("Total cost", "cost_total", "usd", -1), ("Cost per case", "cost_per_case", "usd", -1),
            ("Latency p50", "latency_p50", "ms", -1), ("Latency p95", "latency_p95", "ms", -1),
            ("To review", "review_n", "int", -1)]
    body = []
    for label, key, kind, better in rows:
        va, vb = a.metrics.get(key), b.metrics.get(key)
        ca = cb = ""
        if better and va is not None and vb is not None and va != vb:
            win_a = (va > vb) if better > 0 else (va < vb)
            ca, cb = (" better", "") if win_a else ("", " better")
        body.append(f'<tr><td>{esc(label)}</td><td class="n{ca}">{_fmt(va, kind)}</td><td class="n{cb}">{_fmt(vb, kind)}</td></tr>')
    return (f'<table class="vs"><thead><tr><th>Measure</th><th>A: {esc(a.run_id)}</th><th>B: {esc(b.run_id)}</th></tr></thead>'
            f'<tbody>{"".join(body)}</tbody></table>')
