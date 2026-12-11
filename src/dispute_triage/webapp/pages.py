"""The four pages of the app. Each page is a function that draws with Streamlit."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import pandas as pd
import streamlit as st

from dispute_triage import live, ui_core
from dispute_triage.backends import FatalBackendError
from dispute_triage.dashboard import Run, all_decisions, row_match, row_route, row_rule
from dispute_triage.evaluate import predicted
from dispute_triage.facts import JUDGMENT_FACTS
from dispute_triage.policy_engine import PolicyConfigError, RuleSet, explain
from dispute_triage.webapp import charts, render

PAGES = ["Overview", "Try a case", "Policy explorer", "Run compare"]
ALL = "All"
FORM_KEYS = ("amount_usd", "merchant", "category", "days_since_transaction", "customer_reason",
             "customer_narrative", "delivery_confirmed", "three_ds_authenticated", "prior_disputes_90d",
             "merchant_evidence")
BLANK = "Blank case (start from scratch)"
MODE_RULES = "Rules only (free)"
MODE_LIVE = "Live Ergo (AWS)"
PAGE_SIZE = 20
JUDGMENT_DEFAULT = {"same_order_duplicate": "no", "signed_delivery_proof": "no"}


def md(html: str) -> None:
    st.markdown(html, unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# Shared state
# ---------------------------------------------------------------------------

def case_options() -> Dict[str, Dict[str, str]]:
    """Picker label to case, original cases first, then the holdout cases."""
    sets = ui_core.load_case_sets()
    out: Dict[str, Dict[str, str]] = {}
    for c in sets["original"]:
        out[ui_core.case_label(c)] = c
    for c in sets["holdout"]:
        out[ui_core.case_label(c) + " \u00b7 holdout"] = c
    return out


def load_case(option: str, assumed: Optional[Dict[str, str]] = None) -> None:
    """Put a case into the form. Used by the picker and by the Policy explorer."""
    options = case_options()
    case = options.get(option)
    if case is None:
        case = ui_core.blank_case()
    values = ui_core.case_form_values(case)
    for k in FORM_KEYS:
        st.session_state[f"case_{k}"] = values[k]
    st.session_state["_case_id"] = case.get("dispute_id", ui_core.PLAYGROUND_ID) or ui_core.PLAYGROUND_ID
    st.session_state["_customer_id"] = case.get("customer_id", "C-000") or "C-000"
    known = assumed or st.session_state.get("_judgments", {}).get(str(case.get("dispute_id", "")))
    for name in JUDGMENT_FACTS:
        st.session_state[f"j_{name}"] = (known or JUDGMENT_DEFAULT).get(name, JUDGMENT_DEFAULT[name])
    st.session_state.pop("live_result", None)
    st.session_state["whatif_fact"] = "None"


def on_pick() -> None:
    load_case(st.session_state.get("case_pick", BLANK))


def init_case_state() -> None:
    if "case_amount_usd" not in st.session_state:
        load_case(BLANK)


# ---------------------------------------------------------------------------
# Overview
# ---------------------------------------------------------------------------

FILTER_WIDGETS = {"decision": "f_decision", "label": "f_label", "rule": "f_rule", "route": "f_route", "match": "f_match"}


def clear_filters() -> None:
    for key in FILTER_WIDGETS.values():
        st.session_state[key] = ALL
    st.session_state["f_text"] = ""
    st.session_state["chart_epoch"] = st.session_state.get("chart_epoch", 0) + 1


def apply_clicks(chart: str, key: str, event: Any) -> None:
    """Turn a new click on a chart into filter values. A click is applied once, not on every rerun."""
    points = []
    try:
        points = list(event["selection"]["points"])
    except (KeyError, TypeError):
        pass
    sig = ui_core.selection_signature(points)
    if sig == st.session_state.get(f"_sig_{key}", ""):
        return
    st.session_state[f"_sig_{key}"] = sig
    for name, value in ui_core.filters_from_selection(chart, points).items():
        st.session_state[FILTER_WIDGETS[name]] = value


def _options(first: str, values: Sequence[str], key: str) -> List[str]:
    opts = [first] + [v for v in values if v]
    current = st.session_state.get(key, first)
    if current not in opts:
        opts.append(current)
    return opts


def chart_card(title: str, text: str) -> None:
    md(f'<p class="card-h">{render.esc(title)}</p><p class="card-s">{render.esc(text)}</p>')


def overview(runs: List[Run], rules: RuleSet, export_dir: str) -> None:
    md(render.page_head("Overview", "Pick a run, then click a chart to filter the cases below."))
    if not runs:
        st.info(f"No runs found in {export_dir}. Make one with dispute-triage run --mock, "
                "or point the Runs folder in the sidebar at a folder with results/run_id=... inside.")
        return
    labels = [ui_core.run_label(r) for r in runs]
    if st.session_state.get("run_pick") not in labels:
        st.session_state.pop("run_pick", None)
    pick = st.selectbox("Run", labels, index=len(labels) - 1, key="run_pick")
    run = runs[labels.index(pick)]

    md(render.run_header(run))
    if run.is_mock:
        md(render.banner(render.MOCK_TEXT))
    md(render.kpis(run))

    decisions = all_decisions([run])
    epoch = st.session_state.get("chart_epoch", 0)
    c1, c2, c3 = st.columns([1, 1.5, 1], gap="medium")
    with c1, st.container(border=True):
        chart_card("Decisions", "Model decisions next to the labels. Click a bar.")
        key = f"chart_decisions_{epoch}"
        ev = st.plotly_chart(charts.decisions_figure(run, decisions), key=key, on_select="rerun",
                             selection_mode="points", theme=None, config=charts.CONFIG)
        apply_clicks("decisions", key, ev)
    with c2, st.container(border=True):
        chart_card("Confusion matrix", "Rows are labels, columns are model decisions. Click a square.")
        key = f"chart_confusion_{epoch}"
        ev = st.plotly_chart(charts.confusion_figure(run, decisions), key=key, on_select="rerun",
                             selection_mode="points", theme=None, config=charts.CONFIG)
        apply_clicks("confusion", key, ev)
    with c3, st.container(border=True):
        chart_card("Rules", "Which rule decided each case, and where it went. Click a bar.")
        key = f"chart_rules_{epoch}"
        ev = st.plotly_chart(charts.rules_figure(run), key=key, on_select="rerun", selection_mode="points",
                             theme=None, config=charts.CONFIG)
        apply_clicks("rules", key, ev)

    md('<div class="sec-h">Cases</div>')
    rows = run.rows
    f1, f2, f3, f4, f5 = st.columns(5)
    sel_decision = f1.selectbox("Model decision", _options(ALL, decisions, "f_decision"), key="f_decision")
    sel_label = f2.selectbox("Label", _options(ALL, decisions, "f_label"), key="f_label")
    rule_values = sorted({row_rule(r) for r in rows} - {""}, key=lambda x: (len(x), x))
    sel_rule = f3.selectbox("Rule", _options(ALL, rule_values, "f_rule"), key="f_rule")
    sel_route = f4.selectbox("Route", _options(ALL, sorted({row_route(r) for r in rows} - {""}), "f_route"), key="f_route")
    sel_match = f5.selectbox("Match", _options(ALL, ["match", "miss", "none"], "f_match"), key="f_match")
    t1, t2 = st.columns([4, 1])
    text = t1.text_input("Search", key="f_text", placeholder="Search ids, merchants, narratives and reasons")
    t2.markdown("<div style='height:1.7rem'></div>", unsafe_allow_html=True)
    t2.button("Clear filters", key="clear_filters", on_click=clear_filters, width="stretch")

    def pick_of(v: str) -> Optional[str]:
        return None if v == ALL else v

    shown = ui_core.filter_rows(rows, decision=pick_of(sel_decision), label=pick_of(sel_label), rule=pick_of(sel_rule),
                                route=pick_of(sel_route), match=pick_of(sel_match), text=text)
    st.caption(f"{len(shown)} of {len(rows)} cases shown")
    tab_cards, tab_table = st.tabs(["Cases", "Table"])
    with tab_cards:
        if not shown:
            st.info("No cases match these filters.")
        for row in shown[:PAGE_SIZE]:
            detail = ui_core.case_detail(row, rules)
            match = row_match(row)
            mark = {"match": "match", "miss": "miss", "none": "no label"}[match]
            with st.expander(f"{row.get('dispute_id', '')}  \u00b7  {predicted(dict(row))}  \u00b7  {mark}  \u00b7  "
                             f"${row.get('amount_usd', '')}".replace("$", "\\$")):
                md(render.case_panel(row, detail))
        if len(shown) > PAGE_SIZE:
            st.caption(f"Showing the first {PAGE_SIZE}. Narrow the filters, or use the Table tab to see all of them.")
    with tab_table:
        frame = pd.DataFrame([{
            "case": r.get("dispute_id", ""), "amount": r.get("amount_usd", ""), "label": r.get("label", ""),
            "decision": predicted(dict(r)), "match": row_match(r), "rule": row_rule(r), "route": row_route(r),
            "confidence": r.get("confidence", ""), "cost_usd": r.get("cost_usd", ""),
            "latency_ms": r.get("latency_ms", "")} for r in shown])
        st.dataframe(frame, width="stretch", hide_index=True)


# ---------------------------------------------------------------------------
# Try a case
# ---------------------------------------------------------------------------

def _form(rules: RuleSet, rules_only: bool) -> None:
    options = case_options()
    st.selectbox("Start from", [BLANK] + list(options), key="case_pick", on_change=on_pick)
    a, b = st.columns(2)
    a.number_input("Amount (USD)", min_value=0.0, step=1.0, format="%.2f", key="case_amount_usd")
    b.number_input("Days since the transaction", min_value=0, step=1, key="case_days_since_transaction")
    a.number_input("Prior disputes, last 90 days", min_value=0, step=1, key="case_prior_disputes_90d")
    b.text_input("Merchant", key="case_merchant")
    reasons = ui_core.reason_options(options.values(), rules)
    if st.session_state.get("case_customer_reason") not in reasons:
        reasons = reasons + [st.session_state.get("case_customer_reason", "")]
    a.selectbox("Customer reason", reasons, key="case_customer_reason")
    b.text_input("Category", key="case_category")
    a.toggle("3-D Secure", key="case_three_ds_authenticated")
    b.toggle("Delivery confirmed", key="case_delivery_confirmed")
    st.text_area("Customer narrative", key="case_customer_narrative", height=90)
    st.text_area("Merchant evidence", key="case_merchant_evidence", height=70)
    exact = sorted({str(c["value"]) for rid in rules.order for c in rules.rules[rid].conditions or []
                    if c["fact"] == "merchant_evidence"})
    if exact:
        st.caption("A rule compares this field word for word with: " + ", ".join(exact))
    if rules_only:
        md('<div class="sec-h">Judgment facts</div>')
        st.caption("In live mode Ergo reads these from the two texts. Here you set them yourself.")
        st.radio("Same order duplicate", list(JUDGMENT_FACTS["same_order_duplicate"]), key="j_same_order_duplicate",
                 horizontal=True)
        st.radio("Signed delivery proof", list(JUDGMENT_FACTS["signed_delivery_proof"]), key="j_signed_delivery_proof",
                 horizontal=True)
    else:
        md('<div class="sec-h">Judgment facts</div>')
        st.caption("Ergo reads these two facts from the texts above and has to back each one with a quote.")


def current_case() -> Dict[str, str]:
    form = {k: st.session_state[f"case_{k}"] for k in FORM_KEYS}
    case = ui_core.normalize_case(form)
    case["dispute_id"] = st.session_state.get("_case_id", ui_core.PLAYGROUND_ID)
    case["customer_id"] = st.session_state.get("_customer_id", "C-000")
    return case


def _what_if(facts: Dict[str, Any], rules: RuleSet) -> None:
    md('<div class="sec-h">What if</div>')
    options = ui_core.flip_options(facts, rules)
    names = ["None"] + list(options)
    if st.session_state.get("whatif_fact") not in names:
        st.session_state["whatif_fact"] = "None"
    c1, c2 = st.columns(2)
    fact = c1.selectbox("Change one fact", names, key="whatif_fact")
    values = options.get(fact, [])
    if st.session_state.get("whatif_value") not in values:
        st.session_state.pop("whatif_value", None)
    value = c2.selectbox("To", values, key="whatif_value", disabled=not values)
    if fact != "None" and value is not None:
        md(render.whatif_html(ui_core.what_if(facts, {fact: value}, rules)))
    flips = ui_core.decision_flips(facts, rules)
    st.caption("Single changes that would give a different decision")
    md(render.flips_html(flips))


def _rules_only(case: Dict[str, str], rules: RuleSet) -> None:
    judgment = {n: st.session_state[f"j_{n}"] for n in JUDGMENT_FACTS}
    problems = ui_core.validate_case(case)
    if problems:
        st.error("The rules cannot run yet: " + "; ".join(problems))
        return
    facts = ui_core.case_facts(case, judgment)
    try:
        trace = explain(facts, rules)
    except PolicyConfigError as e:
        st.error(str(e))
        return
    md(render.verdict_html(trace))
    md('<div class="sec-h">Rule trace, in policy order</div>')
    md(render.trace_html(trace))
    _what_if(facts, rules)


def _live(case: Dict[str, str], rules: RuleSet) -> None:
    status = live.aws_status()
    if status.ready:
        md(render.banner(status.message, "info"))
    else:
        md(render.setup_html(status.message, status.region))
    st.caption("Single shot: your edited case goes straight into the prompt, so every edit counts. "
               "The lookup tools read the saved tables and would ignore your edits.")
    clicked = st.button("Run on Ergo", key="run_live", type="primary", disabled=not status.ready)
    if clicked:
        problems = ui_core.validate_case(case)
        if problems:
            st.error("Fix the case first: " + "; ".join(problems))
        else:
            policy_path = ui_core.default_data_dir() / "policy.md"
            try:
                policy = policy_path.read_text(encoding="utf-8")
                with st.spinner("Calling Amazon Bedrock"):
                    backend = live.make_backend()
                    result = live.run_live(case, backend, policy, rules)
                st.session_state["live_result"] = {"case": dict(case), "result": result}
            except FatalBackendError as e:
                st.error(str(e))
            except OSError as e:
                st.error(f"Could not read the policy text: {e}")
    saved = st.session_state.get("live_result")
    if saved:
        if saved["case"] != case:
            st.caption("The case changed since this run. Press Run on Ergo to run it again.")
        md(render.live_html(saved["result"], saved["case"]))
        with st.expander("Raw model replies"):
            for stage, text in saved["result"].replies:
                st.caption(stage)
                st.code(text, language="json")


def playground(runs: List[Run], rules: RuleSet) -> None:
    md(render.page_head("Try a case", "Edit a dispute and watch the rules decide it, one rule at a time."))
    init_case_state()
    if runs:
        st.session_state["_judgments"] = ui_core.judgments_from_run(runs[-1])
    mode = st.radio("Mode", [MODE_RULES, MODE_LIVE], key="play_mode", horizontal=True)
    rules_only = mode == MODE_RULES
    left, right = st.columns([5, 6], gap="large")
    with left:
        _form(rules, rules_only)
    case = current_case()
    with right:
        if rules_only:
            _rules_only(case, rules)
        else:
            _live(case, rules)


# ---------------------------------------------------------------------------
# Policy explorer
# ---------------------------------------------------------------------------

def open_example(option: str, assumed: Dict[str, str]) -> None:
    st.session_state["page"] = "Try a case"
    st.session_state["play_mode"] = MODE_RULES
    st.session_state["case_pick"] = option
    load_case(option, assumed)


def policy_explorer(rules: RuleSet) -> None:
    md(render.page_head("Policy explorer", "The rules in the order they are applied. The first rule that matches decides."))
    cards = ui_core.rule_cards(rules)
    md(render.order_strip(rules.order))
    options = case_options()
    label_by_id = {c["dispute_id"]: label for label, c in options.items()}
    examples = ui_core.rule_examples(list(options.values()), rules)
    for card in cards:
        with st.expander(f"{card.position}. {card.id}  \u00b7  {card.outcome}", expanded=card.position == 1):
            md(f'{render.decision_pill(card.outcome)} <span class="muted">is the outcome when this rule decides.</span>')
            st.write(card.description)
            md('<div class="sec-h">Conditions, all must hold</div>' + render.conditions_list(card.conditions))
            if card.reads_judgment:
                st.caption("Reads a judgment fact that Ergo extracts with a quote: " + ", ".join(card.reads_judgment))
            ex = examples.get(card.id)
            md('<div class="sec-h">Example from the data</div>')
            if ex is None:
                st.write("No example in the data reaches this rule.")
                continue
            md(render.example_html(ex, card.outcome))
            if not ex.label_agrees:
                st.caption("The label of this case differs from the rule outcome, so it is the closest example the data has.")
            st.button("Open in the playground", key=f"open_{card.id}", on_click=open_example,
                      args=(label_by_id[ex.case["dispute_id"]], ex.assumed))


# ---------------------------------------------------------------------------
# Run compare
# ---------------------------------------------------------------------------

def default_pair(runs: List[Run]) -> Tuple[int, int]:
    """Two runs that share the most cases, so the first view has something to compare. Newest wins a tie."""
    n = len(runs)
    if n < 2:
        return 0, max(0, n - 1)
    ids = [{str(r.get("dispute_id", "")) for r in run.rows} for run in runs]
    best = (-1, 0, 0)
    for i in range(n):
        for j in range(i + 1, n):
            shared = len(ids[i] & ids[j])
            if shared >= best[0]:
                best = (shared, i, j)
    return best[1], best[2]


def run_compare(runs: List[Run]) -> None:
    md(render.page_head("Run compare", "Pick two runs, for example tools on against tools off, and see where they differ."))
    if not runs:
        st.info("No runs found. Point the Runs folder in the sidebar at a folder with at least two runs.")
        return
    labels = [ui_core.run_label(r) for r in runs]
    for key in ("cmp_a", "cmp_b"):
        if st.session_state.get(key) not in labels:
            st.session_state.pop(key, None)
    ia, ib = default_pair(runs)
    a_col, b_col = st.columns(2)
    la = a_col.selectbox("Run A", labels, index=ia, key="cmp_a")
    lb = b_col.selectbox("Run B", labels, index=ib, key="cmp_b")
    run_a, run_b = runs[labels.index(la)], runs[labels.index(lb)]
    if run_a.is_mock or run_b.is_mock:
        md(render.banner(render.MOCK_TEXT))
    cmp = ui_core.compare_runs(run_a, run_b)
    md(render.compare_summary(cmp))
    md(render.side_by_side(run_a, run_b))
    if cmp.n_both == 0:
        st.info("These two runs have no cases in common, for example the original cases against the holdout cases. "
                "Compare the numbers above instead.")
        return
    if run_a.metrics.get("n_labeled") and (cmp.a_only_correct or cmp.b_only_correct):
        st.caption(f"Only A is right on {cmp.a_only_correct} cases. Only B is right on {cmp.b_only_correct} cases.")
    md('<div class="sec-h">Where the decisions go</div>')
    decisions = all_decisions([run_a, run_b])
    key = f"chart_compare_{st.session_state.get('cmp_epoch', 0)}"
    left, right = st.columns([3, 4], gap="large")
    with left, st.container(border=True):
        chart_card("Run A against run B", "Off the diagonal means the runs disagree. Click a square.")
        ev = st.plotly_chart(charts.compare_figure(cmp.matrix, decisions), key=key, on_select="rerun",
                             selection_mode="points", theme=None, config=charts.CONFIG)
        points = []
        try:
            points = list(ev["selection"]["points"])
        except (KeyError, TypeError):
            pass
        sig = ui_core.selection_signature(points)
        if sig != st.session_state.get("_sig_compare", ""):
            st.session_state["_sig_compare"] = sig
            st.session_state["cmp_cell"] = ui_core.filters_from_selection("compare", points) or None
    with right:
        only_diff = st.toggle("Show only the cases that differ", value=True, key="cmp_only_diff")
        cell = st.session_state.get("cmp_cell")
        pairs = cmp.pairs
        if cell:
            pairs = [p for p in pairs if p.a_decision == cell["a"] and p.b_decision == cell["b"]]
            st.caption(f"Showing A = {cell['a']}, B = {cell['b']}")
            if st.button("Show all squares", key="cmp_clear"):
                st.session_state["cmp_cell"] = None
                st.session_state["cmp_epoch"] = st.session_state.get("cmp_epoch", 0) + 1
                st.rerun()
        if only_diff:
            pairs = [p for p in pairs if p.differs]
        if only_diff and cmp.n_differ == 0:
            st.success("No differences. Both runs made the same decision on every shared case.")
        else:
            frame = pd.DataFrame([{
                "case": p.dispute_id, "label": p.label, "A decision": p.a_decision, "B decision": p.b_decision,
                "A right": "" if p.a_correct is None else ("yes" if p.a_correct else "no"),
                "B right": "" if p.b_correct is None else ("yes" if p.b_correct else "no")} for p in pairs])
            st.dataframe(frame, width="stretch", hide_index=True)
    if cmp.only_a or cmp.only_b:
        st.caption(f"Only in A: {len(cmp.only_a)} cases. Only in B: {len(cmp.only_b)} cases.")
