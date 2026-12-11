"""The interactive app, driven with Streamlit's AppTest. Rules-only mode and fake live backends. No AWS."""
import re

import pytest

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest

from dispute_triage import live, ui_core
from dispute_triage.backends import MockBackend
from dispute_triage.dashboard import load_runs
from dispute_triage.policy_engine import decide, load_rules

from conftest import ROOT
from ui_helpers import copy_run_with_changes, mock_run, read_results

APP = str(ROOT / "app" / "triage_app.py")
PAGES = ["Overview", "Try a case", "Policy explorer", "Run compare"]


@pytest.fixture(scope="module")
def export_root(tmp_path_factory):
    root = tmp_path_factory.mktemp("appruns")
    mock_run(root, "tools", tools=True)
    plain = mock_run(root, "plain", tools=False)
    _, rows = read_results(plain)
    swap = lambda d: "request_info" if d != "request_info" else "deny_with_reason"
    copy_run_with_changes(plain, "20261211T020000Z-edit", {i: swap(rows[i]["decision"]) for i in (0, 1, 2)})
    return root


def new_app(monkeypatch, folder, page=None):
    monkeypatch.setenv("DISPUTE_TRIAGE_EXPORT_DIR", str(folder))
    at = AppTest.from_file(APP, default_timeout=90)
    at.run()
    assert not at.exception, at.exception
    if page:
        at.radio(key="page").set_value(page).run()
        assert not at.exception, at.exception
    return at


def html(at):
    return "\n".join(m.value for m in at.markdown)


def all_html(at):
    parts = [html(at)]
    for e in at.expander:
        parts.append("\n".join(m.value for m in e.markdown))
    return "\n".join(parts)


@pytest.fixture
def rules():
    return load_rules()


# ---- shell ---------------------------------------------------------------------------------------

def test_the_app_starts_on_the_overview_with_four_pages(monkeypatch, export_root):
    at = new_app(monkeypatch, export_root)
    assert list(at.radio(key="page").options) == PAGES
    assert at.radio(key="page").value == "Overview"


def test_every_page_renders_without_an_error(monkeypatch, export_root):
    at = new_app(monkeypatch, export_root)
    for name in PAGES:
        at.radio(key="page").set_value(name).run()
        assert not at.exception, (name, at.exception)


def test_the_page_uses_the_shared_palette_and_font(monkeypatch, export_root):
    at = new_app(monkeypatch, export_root)
    css = html(at)
    for color in ("#0f172a", "#1d4ed8", "#15803d", "#b45309", "#b91c1c"):
        assert color in css
    assert "Inter" in css


# ---- overview ------------------------------------------------------------------------------------

def test_overview_lists_every_run_and_shows_the_kpi_cards(monkeypatch, export_root):
    at = new_app(monkeypatch, export_root)
    runs = ui_core.load_all_runs([str(export_root)])
    assert len(at.selectbox(key="run_pick").options) == len(runs) == 3
    text = html(at)
    assert 'class="kpi"' in text and "Accuracy" in text
    assert "MOCK RUN" in text


def test_overview_has_three_charts_you_can_click(monkeypatch, export_root):
    at = new_app(monkeypatch, export_root)
    assert len(at.get("plotly_chart")) >= 3


def current_run(at):
    runs = ui_core.load_all_runs([str(at.session_state["export_dir"])])
    label = at.selectbox(key="run_pick").value
    return next(r for r in runs if ui_core.run_label(r) == label)


def test_filters_narrow_the_case_list_and_the_count(monkeypatch, export_root):
    at = new_app(monkeypatch, export_root)
    run = current_run(at)
    total = len(run.rows)
    decisions = sorted({r["decision"] for r in run.rows})
    target = decisions[0]
    expected = len(ui_core.filter_rows(run.rows, decision=target))
    at.selectbox(key="f_decision").set_value(target).run()
    assert not at.exception
    assert f"{expected} of {total} cases shown" in [c.value for c in at.caption]
    assert len(at.expander) == min(expected, 20)


def test_a_rule_filter_and_a_text_search_combine(monkeypatch, export_root):
    at = new_app(monkeypatch, export_root)
    run = current_run(at)
    rule = sorted({ui_core.row_rule(r) for r in run.rows})[0]
    at.selectbox(key="f_rule").set_value(rule).run()
    word = run.rows[0]["merchant"].split()[0].lower()
    at.text_input(key="f_text").set_value(word).run()
    expected = len(ui_core.filter_rows(run.rows, rule=rule, text=word))
    assert f"{expected} of {len(run.rows)} cases shown" in [c.value for c in at.caption]


def test_clear_filters_brings_every_case_back(monkeypatch, export_root):
    at = new_app(monkeypatch, export_root)
    run = current_run(at)
    at.selectbox(key="f_decision").set_value(sorted({r["decision"] for r in run.rows})[0]).run()
    at.button(key="clear_filters").click().run()
    assert at.selectbox(key="f_decision").value == "All"
    assert f"{len(run.rows)} of {len(run.rows)} cases shown" in [c.value for c in at.caption]


def test_a_case_expands_to_facts_quotes_rule_path_and_checker(monkeypatch, export_root):
    at = new_app(monkeypatch, export_root)
    text = "\n".join(m.value for m in at.expander[0].markdown)
    for needle in ("Facts", "Extracted facts", "Rule path", "Checker"):
        assert needle in text


def test_the_run_picker_switches_the_run(monkeypatch, export_root):
    at = new_app(monkeypatch, export_root)
    options = list(at.selectbox(key="run_pick").options)
    at.selectbox(key="run_pick").set_value(options[0]).run()
    assert not at.exception
    run = current_run(at)
    assert f"{len(run.rows)} of {len(run.rows)} cases shown" in [c.value for c in at.caption]


def test_no_runs_gives_a_friendly_message_and_the_other_pages_still_work(monkeypatch, tmp_path):
    at = new_app(monkeypatch, tmp_path / "missing")
    assert any("No runs found" in w.value for w in list(at.info) + list(at.warning))
    at.radio(key="page").set_value("Try a case").run()
    assert not at.exception
    at.radio(key="page").set_value("Policy explorer").run()
    assert not at.exception


# ---- try a case ----------------------------------------------------------------------------------

def trace_of(at):
    text = html(at)
    steps = re.findall(r'class="step (pass|fail|skip)( deciding)?"', text)
    verdict = re.search(r'class="verdict[^"]*" data-decision="([a-z_]+)" data-rule="(P\d+)"', text)
    return steps, verdict


KINDS = ("number_input", "toggle", "selectbox", "text_input", "text_area", "radio")


def widget(at, key):
    for kind in KINDS:
        for w in getattr(at, kind):
            if w.key == key:
                return w
    raise KeyError(key)


def set_case(at, **values):
    for key, value in values.items():
        widget(at, key).set_value(value)
    at.run()
    assert not at.exception, at.exception


def test_the_playground_starts_in_rules_only_mode_with_a_blank_case_and_a_trace(monkeypatch, export_root):
    at = new_app(monkeypatch, export_root, "Try a case")
    assert at.radio(key="play_mode").value.startswith("Rules only")
    assert at.selectbox(key="case_pick").options[0].startswith("Blank case")
    steps, verdict = trace_of(at)
    assert len(steps) == 9 and verdict is not None


def test_picking_a_case_fills_the_form(monkeypatch, export_root):
    at = new_app(monkeypatch, export_root, "Try a case")
    sets = ui_core.load_case_sets()
    case = sets["original"][0]
    option = next(o for o in at.selectbox(key="case_pick").options if case["dispute_id"] in o)
    at.selectbox(key="case_pick").set_value(option).run()
    assert not at.exception
    assert at.number_input(key="case_amount_usd").value == pytest.approx(float(case["amount_usd"]))
    assert at.selectbox(key="case_customer_reason").value == case["customer_reason"]
    assert at.text_area(key="case_customer_narrative").value == case["customer_narrative"]
    assert at.toggle(key="case_three_ds_authenticated").value == (case["three_ds_authenticated"] == "True")


def test_the_trace_matches_the_engine_for_every_case_in_the_data(monkeypatch, export_root, rules):
    at = new_app(monkeypatch, export_root, "Try a case")
    options = list(at.selectbox(key="case_pick").options)[1:]
    sets = ui_core.load_case_sets()
    cases = sets["original"] + sets["holdout"]
    assert len(options) == len(cases)
    for idx in (0, 3, 7, len(options) - 1):
        at.selectbox(key="case_pick").select_index(idx + 1).run()
        assert not at.exception
        j = {"same_order_duplicate": at.radio(key="j_same_order_duplicate").value,
             "signed_delivery_proof": at.radio(key="j_signed_delivery_proof").value}
        expected = decide(ui_core.case_facts(cases[idx], j), rules)
        steps, verdict = trace_of(at)
        assert verdict.groups() == (expected.decision, expected.rule_id)
        assert [s for s, _ in steps].count("pass") == 1
        assert [i for i, (s, d) in enumerate(steps) if d] == [rules.order.index(expected.rule_id)]


def test_editing_the_amount_changes_the_decision_and_the_deciding_rule(monkeypatch, export_root):
    at = new_app(monkeypatch, export_root, "Try a case")
    set_case(at, case_customer_reason="item_not_received", case_amount_usd=50.0, case_prior_disputes_90d=0,
             case_days_since_transaction=10, case_three_ds_authenticated=True,
             case_merchant_evidence="none provided")
    assert trace_of(at)[1].groups() == ("auto_credit", "P2")
    set_case(at, case_amount_usd=5000.0)
    assert trace_of(at)[1].groups() == ("human_review", "P8")


def test_the_judgment_toggles_change_the_trace(monkeypatch, export_root):
    at = new_app(monkeypatch, export_root, "Try a case")
    set_case(at, case_customer_reason="item_not_received", case_amount_usd=50.0, case_prior_disputes_90d=0,
             case_days_since_transaction=10, case_three_ds_authenticated=True, case_merchant_evidence="none provided")
    set_case(at, j_signed_delivery_proof="yes")
    assert trace_of(at)[1].groups() == ("human_review", "P4")
    set_case(at, j_signed_delivery_proof="no", case_customer_reason="duplicate_charge", j_same_order_duplicate="yes")
    assert trace_of(at)[1].groups() == ("auto_credit", "P6")


def test_the_steps_after_the_deciding_rule_are_skipped(monkeypatch, export_root):
    at = new_app(monkeypatch, export_root, "Try a case")
    set_case(at, case_customer_reason="fraud_unauthorized", case_three_ds_authenticated=False)
    steps, verdict = trace_of(at)
    assert verdict.groups()[1] == "P3"
    assert [s for s, _ in steps] == ["pass"] + ["skip"] * 8


def test_what_if_shows_how_one_change_moves_the_decision(monkeypatch, export_root, rules):
    at = new_app(monkeypatch, export_root, "Try a case")
    set_case(at, case_customer_reason="item_not_received", case_amount_usd=50.0, case_prior_disputes_90d=0,
             case_days_since_transaction=10, case_three_ds_authenticated=True, case_merchant_evidence="none provided",
             j_same_order_duplicate="no", j_signed_delivery_proof="no")
    assert at.selectbox(key="whatif_fact").options[0] == "None"
    at.selectbox(key="whatif_fact").set_value("prior_disputes_90d").run()
    values = list(at.selectbox(key="whatif_value").options)
    big = next(v for v in values if float(v) >= 3)
    at.selectbox(key="whatif_value").set_value(big).run()
    assert not at.exception
    m = re.search(r'class="whatif" data-changed="(true|false)" data-before="([a-z_]+)" data-after="([a-z_]+)"', html(at))
    assert m and m.groups() == ("true", "auto_credit", "human_review")


def test_live_mode_without_aws_shows_the_setup_steps_and_cannot_run(monkeypatch, export_root):
    monkeypatch.delenv("AWS_PROFILE", raising=False)
    at = new_app(monkeypatch, export_root, "Try a case")
    mode = next(o for o in at.radio(key="play_mode").options if o.startswith("Live"))
    at.radio(key="play_mode").set_value(mode).run()
    assert not at.exception
    assert at.button(key="run_live").disabled is True
    text = html(at) + "\n".join(w.value for w in list(at.warning) + list(at.info))
    assert "AWS_PROFILE" in text and "us-east-1" in text


def ready_status():
    return live.AwsStatus(ready=True, profile="demo", region="us-east-1", message="ready")


def test_live_mode_runs_the_real_pipeline_only_when_you_press_the_button(monkeypatch, export_root):
    calls = []
    monkeypatch.setattr(live, "aws_status", lambda *a, **k: ready_status())
    monkeypatch.setattr(live, "make_backend", lambda *a, **k: calls.append(1) or MockBackend())
    at = new_app(monkeypatch, export_root, "Try a case")
    mode = next(o for o in at.radio(key="play_mode").options if o.startswith("Live"))
    at.radio(key="play_mode").set_value(mode).run()
    set_case(at, case_customer_reason="duplicate_charge", case_amount_usd=50.0, case_prior_disputes_90d=0,
             case_days_since_transaction=10, case_three_ds_authenticated=True,
             case_customer_narrative="I was charged twice for the same order.", case_merchant_evidence="none provided")
    assert calls == [] and at.button(key="run_live").disabled is False
    at.button(key="run_live").click().run()
    assert not at.exception, at.exception
    assert calls == [1]
    text = all_html(at)
    assert 'class="live-result"' in text and 'class="live-cost"' in text
    assert "<mark" in text
    assert "MOCK" in text


def test_live_mode_shows_a_setup_error_instead_of_crashing(monkeypatch, export_root):
    from dispute_triage.backends import CredentialsSetupError

    def boom(*a, **k):
        raise CredentialsSetupError("no credentials here")

    monkeypatch.setattr(live, "aws_status", lambda *a, **k: ready_status())
    monkeypatch.setattr(live, "make_backend", boom)
    at = new_app(monkeypatch, export_root, "Try a case")
    mode = next(o for o in at.radio(key="play_mode").options if o.startswith("Live"))
    at.radio(key="play_mode").set_value(mode).run()
    at.button(key="run_live").click().run()
    assert not at.exception
    assert any("no credentials here" in e.value for e in at.error)


# ---- policy explorer -----------------------------------------------------------------------------

def test_the_policy_explorer_lists_the_rules_in_order(monkeypatch, export_root, rules):
    at = new_app(monkeypatch, export_root, "Policy explorer")
    labels = [e.label for e in at.expander]
    assert len(labels) == len(rules.order)
    for label, rid in zip(labels, rules.order):
        assert rid in label
    text = all_html(at)
    for rid in rules.order:
        assert rules.rules[rid].description.split(":")[0] in text


def test_each_rule_shows_an_example_from_the_data_when_one_exists(monkeypatch, export_root, rules):
    at = new_app(monkeypatch, export_root, "Policy explorer")
    examples = ui_core.rule_examples(ui_core.all_cases(), rules)
    for rid, expander in zip(rules.order, at.expander):
        body = "\n".join(m.value for m in expander.markdown)
        if examples[rid] is None:
            assert "No example in the data" in body
        else:
            assert examples[rid].case["dispute_id"] in body


def test_open_in_the_playground_loads_the_example(monkeypatch, export_root, rules):
    at = new_app(monkeypatch, export_root, "Policy explorer")
    examples = ui_core.rule_examples(ui_core.all_cases(), rules)
    rid = next(r for r in rules.order if examples[r] is not None)
    at.button(key=f"open_{rid}").click().run()
    assert not at.exception
    assert at.radio(key="page").value == "Try a case"
    assert examples[rid].case["dispute_id"] in at.selectbox(key="case_pick").value
    assert trace_of(at)[1].groups()[1] == rid


# ---- run compare ---------------------------------------------------------------------------------

def pick_by_id(at, key, run_id):
    return next(o for o in at.selectbox(key=key).options if run_id in o)


def test_compare_shows_how_many_cases_differ_and_lists_them(monkeypatch, export_root):
    at = new_app(monkeypatch, export_root, "Run compare")
    runs = {r.run_id: r for r in ui_core.load_all_runs([str(export_root)])}
    edited = "20261211T020000Z-edit"
    original = next(i for i, r in runs.items() if i != edited and r.mode == "No tools")
    at.selectbox(key="cmp_a").set_value(pick_by_id(at, "cmp_a", original)).run()
    at.selectbox(key="cmp_b").set_value(pick_by_id(at, "cmp_b", edited)).run()
    assert not at.exception
    m = re.search(r'class="cmp-summary" data-both="(\d+)" data-differ="(\d+)"', html(at))
    cmp = ui_core.compare_runs(runs[original], runs[edited])
    assert m and (int(m.group(1)), int(m.group(2))) == (cmp.n_both, cmp.n_differ) and cmp.n_differ == 3
    assert len(at.dataframe[-1].value) == 3


def test_comparing_a_run_with_itself_finds_no_differences(monkeypatch, export_root):
    at = new_app(monkeypatch, export_root, "Run compare")
    at.selectbox(key="cmp_b").set_value(at.selectbox(key="cmp_a").value).run()
    assert not at.exception
    assert 'data-differ="0"' in html(at)
    assert any("No differences" in (i.value if hasattr(i, "value") else "") for i in list(at.info) + list(at.success))


def test_show_all_cases_turns_off_the_differences_only_filter(monkeypatch, export_root):
    at = new_app(monkeypatch, export_root, "Run compare")
    assert at.toggle(key="cmp_only_diff").value is True
    at.toggle(key="cmp_only_diff").set_value(False).run()
    assert not at.exception
    runs = ui_core.load_all_runs([str(export_root)])
    cmp = ui_core.compare_runs(*[next(r for r in runs if ui_core.run_label(r) == at.selectbox(key=k).value)
                                 for k in ("cmp_a", "cmp_b")])
    assert len(at.dataframe[-1].value) == cmp.n_both
