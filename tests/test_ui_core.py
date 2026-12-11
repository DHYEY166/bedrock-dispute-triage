"""Pure helpers behind the interactive app. No Streamlit here."""
import itertools
import json

import pytest

from dispute_triage import ui_core
from dispute_triage.dashboard import Run, load_runs, run_metrics
from dispute_triage.facts import JUDGMENT_FACTS
from dispute_triage.policy_engine import decide, explain, load_rules

from conftest import ROOT, dispute_rows, holdout_rows
from ui_helpers import all_cases, copy_run_with_changes, judgments, make_row, mock_run

J = judgments()
NEUTRAL = {"same_order_duplicate": "no", "signed_delivery_proof": "no"}


@pytest.fixture(scope="module")
def rules():
    return load_rules()


def base_case(**kw):
    case = ui_core.blank_case()
    case.update({"amount_usd": "50", "days_since_transaction": "10", "prior_disputes_90d": "0",
                 "customer_reason": "item_not_received", "three_ds_authenticated": "True",
                 "merchant_evidence": "none provided"})
    case.update(kw)
    return case


# ---- the case form -------------------------------------------------------------------------

def test_a_blank_case_has_every_fact_the_rules_read(rules):
    case = ui_core.blank_case()
    assert all(isinstance(v, str) for v in case.values())
    trace = ui_core.trace_case(case, NEUTRAL, rules)
    assert trace.decision


def test_normalize_turns_form_values_into_the_strings_the_engine_reads():
    out = ui_core.normalize_case({"amount_usd": 19.99, "prior_disputes_90d": 2, "three_ds_authenticated": False,
                                  "delivery_confirmed": True, "merchant": "  Acme ", "days_since_transaction": 30.0})
    assert out == {"amount_usd": "19.99", "prior_disputes_90d": "2", "three_ds_authenticated": "False",
                   "delivery_confirmed": "True", "merchant": "Acme", "days_since_transaction": "30"}


@pytest.mark.parametrize("case", all_cases(), ids=lambda c: c["dispute_id"])
def test_the_form_round_trip_keeps_every_decision(case, rules):
    form = ui_core.case_form_values(case)
    back = ui_core.normalize_case(form)
    merged = dict(case, **back)
    j = J[case["dispute_id"]]
    assert decide(dict(merged, **j), rules).rule_id == decide(dict(case, **j), rules).rule_id


def test_form_values_are_typed_for_the_widgets():
    form = ui_core.case_form_values(dispute_rows()[0])
    assert isinstance(form["amount_usd"], float)
    assert isinstance(form["days_since_transaction"], int) and isinstance(form["prior_disputes_90d"], int)
    assert isinstance(form["three_ds_authenticated"], bool) and isinstance(form["delivery_confirmed"], bool)
    assert isinstance(form["customer_narrative"], str)


def test_a_case_from_the_data_has_no_problems_and_bad_values_are_named():
    assert ui_core.validate_case(dispute_rows()[0]) == []
    problems = ui_core.validate_case(base_case(amount_usd="-5", days_since_transaction="soon"))
    assert any("amount_usd" in p for p in problems)
    assert any("days_since_transaction" in p for p in problems)


def test_case_facts_merge_the_judgment_facts_and_refuse_values_that_are_not_allowed():
    merged = ui_core.case_facts(base_case(), {"same_order_duplicate": "yes", "signed_delivery_proof": "no"})
    assert merged["same_order_duplicate"] == "yes" and merged["amount_usd"] == "50"
    with pytest.raises(ValueError, match="same_order_duplicate"):
        ui_core.case_facts(base_case(), {"same_order_duplicate": "maybe", "signed_delivery_proof": "no"})


def test_trace_case_runs_the_policy_engine(rules):
    j = {"same_order_duplicate": "no", "signed_delivery_proof": "yes"}
    trace = ui_core.trace_case(base_case(), j, rules)
    expected = explain(ui_core.case_facts(base_case(), j), rules)
    assert (trace.decision, trace.rule_id) == (expected.decision, expected.rule_id) == ("human_review", "P4")


def test_the_case_sets_are_the_original_and_the_holdout_cases():
    sets = ui_core.load_case_sets()
    assert [c["dispute_id"] for c in sets["original"]] == [r["dispute_id"] for r in dispute_rows()]
    assert [c["dispute_id"] for c in sets["holdout"]] == [r["dispute_id"] for r in holdout_rows()]


def test_a_case_label_for_the_picker_names_the_id_the_reason_and_the_amount():
    case = dispute_rows()[0]
    label = ui_core.case_label(case)
    assert case["dispute_id"] in label and case["customer_reason"] in label and "19.99" in label


# ---- what if -------------------------------------------------------------------------------

def test_flip_options_offer_other_values_for_every_fact_the_rules_read(rules):
    facts = ui_core.case_facts(base_case(), NEUTRAL)
    opts = ui_core.flip_options(facts, rules)
    assert set(opts["same_order_duplicate"]) == {"yes", "unsure"}
    assert opts["signed_delivery_proof"] == ["yes"]
    assert opts["three_ds_authenticated"] == ["False"]
    assert any(float(v) >= 100 for v in opts["amount_usd"]) and any(float(v) >= 1000 for v in opts["amount_usd"])
    assert any(float(v) > 120 for v in opts["days_since_transaction"])
    assert all(v != facts[k] for k, vs in opts.items() for v in vs)


def test_every_flip_option_can_be_traced(rules):
    facts = ui_core.case_facts(base_case(), NEUTRAL)
    for fact, values in ui_core.flip_options(facts, rules).items():
        for v in values:
            assert explain(dict(facts, **{fact: v}), rules).decision


def test_what_if_returns_the_trace_before_and_after_one_change(rules):
    facts = ui_core.case_facts(base_case(), NEUTRAL)
    w = ui_core.what_if(facts, {"amount_usd": "5000"}, rules)
    assert (w.before.decision, w.before.rule_id) == ("auto_credit", "P2")
    assert (w.after.decision, w.after.rule_id) == ("human_review", "P8")
    assert w.changed is True and w.changes == {"amount_usd": "5000"}
    same = ui_core.what_if(facts, {"merchant": "Other"}, rules)
    assert same.changed is False


def test_decision_flips_lists_each_single_change_that_changes_the_decision(rules):
    facts = ui_core.case_facts(base_case(), NEUTRAL)
    flips = ui_core.decision_flips(facts, rules)
    assert flips, "a small clean case has changes that flip it"
    before = decide(facts, rules).decision
    for f in flips:
        after = decide(dict(facts, **{f.fact: f.to_value}), rules)
        assert f.from_value == facts[f.fact]
        assert (f.decision, f.rule_id) == (after.decision, after.rule_id) and f.decision != before
    assert {"amount_usd", "prior_disputes_90d"} <= {f.fact for f in flips}


# ---- policy explorer -----------------------------------------------------------------------

def test_rule_cards_come_in_rule_order_with_plain_conditions(rules):
    cards = ui_core.rule_cards(rules)
    assert [c.id for c in cards] == rules.order
    assert [c.position for c in cards] == list(range(1, len(rules.order) + 1))
    p2 = next(c for c in cards if c.id == "P2")
    assert "amount_usd is less than 100" in p2.conditions
    assert p2.outcome == "auto_credit" and p2.description
    p7 = next(c for c in cards if c.id == "P7")
    assert p7.conditions == []
    p6 = next(c for c in cards if c.id == "P6")
    assert p6.reads_judgment == ["same_order_duplicate"]


@pytest.mark.parametrize("op,text", [("lte", "is at most"), ("gte", "is at least"), ("gt", "is more than"),
                                     ("eq", "is"), ("ne", "is not"), ("in", "is one of"), ("not_in", "is not one of")])
def test_each_operator_reads_as_plain_english(op, text):
    value = ["a", "b"] if op in ("in", "not_in") else 5
    out = ui_core.describe_condition({"fact": "x", "op": op, "value": value})
    assert out.startswith("x " + text + " ")


def test_examples_are_real_cases_that_each_rule_decides(rules):
    cases = all_cases()
    examples = ui_core.rule_examples(cases, rules)
    assert set(examples) == set(rules.order)
    combos = [dict(zip(JUDGMENT_FACTS, vs)) for vs in itertools.product(*JUDGMENT_FACTS.values())]
    for rid, ex in examples.items():
        reachable = any(decide(dict(c, **j), rules).rule_id == rid for c in cases for j in combos)
        assert (ex is not None) == reachable
        if ex is not None:
            assert decide(dict(ex.case, **ex.assumed), rules).rule_id == rid
            assert ex.case in cases
            assert set(ex.assumed) == set(JUDGMENT_FACTS)


def test_examples_prefer_a_case_whose_label_agrees_with_the_rule(rules):
    examples = ui_core.rule_examples(all_cases(), rules)
    for rid, ex in examples.items():
        if ex is None:
            continue
        agree_exists = any(
            decide(dict(c, **j), rules).rule_id == rid and c["label"] == rules.rules[rid].outcome
            for c in all_cases() for j in [dict(NEUTRAL)] + [dict(zip(JUDGMENT_FACTS, vs)) for vs in
                                                              itertools.product(*JUDGMENT_FACTS.values())])
        assert ex.label_agrees == (ex.case["label"] == rules.rules[rid].outcome)
        if agree_exists:
            assert ex.label_agrees


def test_examples_use_the_careful_judgment_values_when_the_rule_does_not_need_yes(rules):
    from dispute_triage.facts import DOWNGRADE

    ex = ui_core.rule_examples(all_cases(), rules)["P2"]
    assert ex is not None and ex.assumed == DOWNGRADE


# ---- filters and chart clicks ----------------------------------------------------------------

ROWS = [
    make_row(1, decision="auto_credit", label="auto_credit", rule_id="P2", route="accept"),
    make_row(2, decision="human_review", label="auto_credit", rule_id="P8", route="human_review", merchant="Zeta Shop",
             customer_narrative="Charged twice"),
    make_row(3, decision="human_review", label="human_review", rule_id="P8", route="accept"),
    make_row(4, decision="escalate_fraud", label="escalate_fraud", rule_id="P3", route="accept"),
]


def ids(rows):
    return [r["dispute_id"] for r in rows]


def test_filter_rows_by_each_key():
    assert ids(ui_core.filter_rows(ROWS, decision="human_review")) == ["X-2", "X-3"]
    assert ids(ui_core.filter_rows(ROWS, label="auto_credit")) == ["X-1", "X-2"]
    assert ids(ui_core.filter_rows(ROWS, rule="P8")) == ["X-2", "X-3"]
    assert ids(ui_core.filter_rows(ROWS, route="human_review")) == ["X-2"]
    assert ids(ui_core.filter_rows(ROWS, match="miss")) == ["X-2"]
    assert ids(ui_core.filter_rows(ROWS, text="zeta")) == ["X-2"]
    assert ids(ui_core.filter_rows(ROWS, text="TWICE")) == ["X-2"]


def test_filters_combine_and_empty_values_mean_all():
    assert ids(ui_core.filter_rows(ROWS, decision="human_review", label="auto_credit")) == ["X-2"]
    assert ids(ui_core.filter_rows(ROWS, decision="", rule=None, text="")) == ids(ROWS)
    assert ui_core.filter_rows(ROWS, decision="deny_with_reason") == []


def test_clicking_a_chart_gives_a_filter():
    assert ui_core.filters_from_selection("decisions", [{"x": "human_review", "y": 2}]) == {"decision": "human_review"}
    assert ui_core.filters_from_selection("confusion", [{"x": "human_review", "y": "auto_credit"}]) == {
        "label": "auto_credit", "decision": "human_review"}
    assert ui_core.filters_from_selection("rules", [{"x": "P8", "y": 2}]) == {"rule": "P8"}
    assert ui_core.filters_from_selection("decisions", []) == {}
    with pytest.raises(ValueError):
        ui_core.filters_from_selection("nope", [{"x": "a"}])


def test_a_selection_signature_changes_only_when_the_selection_changes():
    a = [{"x": "P8", "y": 2}]
    assert ui_core.selection_signature(a) == ui_core.selection_signature([dict(a[0])])
    assert ui_core.selection_signature(a) != ui_core.selection_signature([{"x": "P3", "y": 1}])
    assert ui_core.selection_signature([]) == ""


# ---- case detail -----------------------------------------------------------------------------

def facts_row(dup=("no", None, None), signed=("no", None, None), **kw):
    def one(t):
        return {"value": t[0], "quote": t[1], "source": t[2]}
    return make_row(9, extracted_facts=json.dumps({"same_order_duplicate": one(dup), "signed_delivery_proof": one(signed)}),
                    **kw)


def test_a_quote_found_in_its_source_is_verified(rules):
    row = facts_row(dup=("yes", "charged twice for order 77", "customer_narrative"), customer_reason="duplicate_charge",
                    customer_narrative="I was charged twice for order 77.", rule_id="P6", rule_decision="auto_credit")
    d = ui_core.case_detail(row, rules)
    dup = next(f for f in d.extracted if f.name == "same_order_duplicate")
    assert (dup.value, dup.status, dup.quote, dup.source) == ("yes", "verified", "charged twice for order 77",
                                                              "customer_narrative")
    assert d.trace.rule_id == "P6"


def test_a_rejected_quote_shows_the_problem(rules):
    row = facts_row(dup=("unsure", "made up words", "customer_narrative"), customer_reason="duplicate_charge",
                    quote_problems="same_order_duplicate: quote 'made up words' is not in customer_narrative",
                    rule_id="P7", rule_decision="request_info")
    dup = next(f for f in ui_core.case_detail(row, rules).extracted if f.name == "same_order_duplicate")
    assert dup.status == "rejected" and "not in customer_narrative" in dup.problem


def test_an_answer_with_no_quote_needed_has_the_status_none(rules):
    d = ui_core.case_detail(facts_row(), rules)
    assert [f.status for f in d.extracted] == ["none", "none"]


def test_case_detail_has_the_checker_result_and_the_model_decision(rules):
    row = facts_row(decision="human_review", rule_id="P2", rule_decision="auto_credit", checker_agrees="0",
                    checker_retry="1", route="human_review", reason="Not sure.")
    d = ui_core.case_detail(row, rules)
    assert d.checker == {"rule_id": "P2", "rule_decision": "auto_credit", "agrees": False, "retried": True,
                         "route": "human_review"}
    assert d.model["decision"] == "human_review" and d.model["reason"] == "Not sure."
    assert d.facts["amount_usd"] == "50.0"


def test_case_detail_without_extracted_facts_still_works(rules):
    d = ui_core.case_detail(make_row(1, extracted_facts="", rule_id=""), rules)
    assert d.extracted == []
    assert d.trace is None and d.trace_error


@pytest.fixture(scope="module")
def mock_export(tmp_path_factory):
    return mock_run(tmp_path_factory.mktemp("core"), "tools", tools=True)


def test_the_rule_path_of_every_run_row_ends_at_the_rule_the_pipeline_used(mock_export, rules):
    run = load_runs(str(mock_export))[0]
    assert run.rows
    for row in run.rows:
        d = ui_core.case_detail(row, rules)
        assert d.trace is not None and d.trace.rule_id == row["rule_id"]


# ---- finding and comparing runs --------------------------------------------------------------

def test_find_export_dirs_finds_nested_exports(tmp_path):
    a = mock_run(tmp_path, "one", limit=3)
    b = mock_run(tmp_path / "deeper", "two", limit=3)
    found = ui_core.find_export_dirs(str(tmp_path))
    assert sorted(found) == sorted([str(a), str(b)])
    assert ui_core.find_export_dirs(str(a)) == [str(a)]
    assert ui_core.find_export_dirs(str(tmp_path / "missing")) == []


def test_load_all_runs_reads_several_folders_and_the_label_tells_runs_apart(tmp_path):
    a = mock_run(tmp_path, "tools", limit=4)
    b = mock_run(tmp_path, "plain", tools=False, limit=4)
    runs = ui_core.load_all_runs([str(tmp_path)])
    assert len(runs) == 2
    labels = [ui_core.run_label(r) for r in runs]
    assert len(set(labels)) == 2
    assert any("Tools on" in l for l in labels) and any("No tools" in l for l in labels)


def make_run(run_id, rows):
    run = Run(run_id, rows[0]["run_timestamp"] if rows else "", rows)
    run.metrics = run_metrics(run)
    return run


def test_compare_pairs_cases_by_id_and_finds_the_differences():
    a_rows = [make_row(1), make_row(2, decision="human_review", label="human_review"), make_row(3), make_row(4)]
    b_rows = [make_row(1), make_row(2, decision="auto_credit", label="human_review"), make_row(3, decision="request_info"),
              make_row(5)]
    cmp = ui_core.compare_runs(make_run("A", a_rows), make_run("B", b_rows))
    assert cmp.n_both == 3 and cmp.n_differ == 2 and cmp.n_same == 1
    assert cmp.only_a == ["X-4"] and cmp.only_b == ["X-5"]
    by_id = {p.dispute_id: p for p in cmp.pairs}
    assert by_id["X-2"].differs and (by_id["X-2"].a_decision, by_id["X-2"].b_decision) == ("human_review", "auto_credit")
    assert by_id["X-2"].a_correct is True and by_id["X-2"].b_correct is False
    assert not by_id["X-1"].differs
    assert cmp.matrix[("human_review", "auto_credit")] == 1 and cmp.matrix[("auto_credit", "auto_credit")] == 1
    assert cmp.a_only_correct == 2 and cmp.b_only_correct == 0


def test_compare_of_runs_with_no_shared_cases_says_so():
    cmp = ui_core.compare_runs(make_run("A", [make_row(1)]), make_run("B", [make_row(2)]))
    assert cmp.n_both == 0 and cmp.pairs == [] and cmp.only_a == ["X-1"] and cmp.only_b == ["X-2"]


def test_compare_with_a_changed_run_copy(tmp_path):
    from ui_helpers import read_results

    export = mock_run(tmp_path, "tools", limit=6)
    _, rows = read_results(export)

    def other(d):
        return "request_info" if d != "request_info" else "deny_with_reason"

    copy_run_with_changes(export, "20261211T060000Z-aaaa", {0: other(rows[0]["decision"]), 2: other(rows[2]["decision"])})
    runs = ui_core.load_all_runs([str(export)])
    assert len(runs) == 2
    first, second = sorted(runs, key=lambda r: r.run_id)
    cmp = ui_core.compare_runs(first, second)
    assert cmp.n_both == 6 and cmp.n_differ == 2
    assert {p.dispute_id for p in cmp.pairs if p.differs} == {rows[0]["dispute_id"], rows[2]["dispute_id"]}


# ---- quote highlight ---------------------------------------------------------------------------

def test_highlight_wraps_the_quote_and_escapes_the_text():
    html = ui_core.highlight_quotes("I was charged <b>twice</b> today", ["charged <b>twice</b>"])
    assert '<mark class="q">charged &lt;b&gt;twice&lt;/b&gt;</mark>' in html
    assert "<b>" not in html


def test_highlight_ignores_case_and_extra_spaces_and_skips_missing_quotes():
    html = ui_core.highlight_quotes("Signed by  J. Doe at the door", ["signed by j. doe", "never there", None, ""])
    assert html.count("<mark") == 1 and "Signed by  J. Doe" in html
    assert ui_core.highlight_quotes("plain text", []) == "plain text"


def test_highlight_marks_two_quotes_in_one_text():
    html = ui_core.highlight_quotes("first part and second part", ["first part", "second part"])
    assert html.count("<mark") == 2
