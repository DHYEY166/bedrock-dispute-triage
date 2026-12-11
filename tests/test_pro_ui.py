"""Tests for the professional dashboard: palette, header, KPI cards, rules, checker panel and case table."""
import csv
import json
import os
import pathlib
import re
import tempfile

import pytest

from conftest import ROOT
from dispute_triage import theme
from dispute_triage.cli import main
from dispute_triage.dashboard import build_figures, generate_dashboard, load_runs, pick_run, rule_breakdown

SCRIPT = "<scr" + "ipt>alert(1)</scr" + "ipt>"
RUN_ID = "20261211T050333Z-0034"
TS = "2026-12-11T05:03:33+00:00"
HEX = re.compile(r"^#[0-9a-f]{6}$")
DECISIONS = ["auto_credit", "request_info", "human_review", "escalate_fraud", "deny_with_reason"]


def make_row(i, **kw):
    row = {
        "run_id": RUN_ID, "run_timestamp": TS, "backend": "bedrock", "model_id": "us.amazon.ergo-1.0",
        "dispute_id": f"D-{1000 + i}", "customer_id": f"C-{i}", "amount_usd": "50.0", "merchant": "VoltMart",
        "category": "electronics", "days_since_transaction": "10", "customer_reason": "item_not_received",
        "customer_narrative": "It never arrived.", "delivery_confirmed": "False", "three_ds_authenticated": "True",
        "prior_disputes_90d": "0", "merchant_evidence": "none provided",
        "decision": "auto_credit", "confidence": "0.9", "policy_clause": "P2", "reason": "Small amount.",
        "missing_info": "", "label": "auto_credit", "is_correct": "1", "valid_json": "1", "repaired": "0",
        "attempts": "1", "input_tokens": "1500", "output_tokens": "500", "cost_usd": "0.004",
        "latency_ms": "3000", "needs_review": "0", "review_reason": "", "tools_mode": "agent",
        "tool_calls": "3", "tools_used": "get_transaction; get_dispute_history", "tool_turns": "1",
        "evidence": "transaction.amount_usd = 50.0 | history.prior_disputes_90d = 0", "tool_cap_hit": "0",
        "extracted_facts": json.dumps({"same_order_duplicate": {"value": "no", "quote": None, "source": None}}),
        "quote_problems": "", "rule_decision": "auto_credit", "rule_id": "P2", "checker_agrees": "1",
        "checker_retry": "0", "route": "accept", "error": "",
    }
    row.update(kw)
    return row


def write_export(root, rows, summary=None, fields=None):
    """Write an export folder the way the CLI does, and return its path."""
    export = root / "export"
    folder = export / "results" / f"run_id={RUN_ID}"
    folder.mkdir(parents=True)
    fields = fields or (list(rows[0].keys()) if rows else list(make_row(0).keys()))
    with open(folder / "results.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow(r)
    if summary is not None:
        sdir = export / "summaries" / f"run_id={RUN_ID}"
        sdir.mkdir(parents=True)
        (sdir / "run_summary.json").write_text(json.dumps(summary), encoding="utf-8")
    return export


def build(tmp_path, rows, summary=None, fields=None):
    export = write_export(tmp_path, rows, summary, fields)
    res = generate_dashboard(str(export), out_dir=str(tmp_path / "dash"), png=False)
    with open(res["html"], encoding="utf-8") as f:
        return f.read()


def page_text(html):
    """The page without script blocks, so the inlined chart library does not matter."""
    return re.sub(r"<script.*?<\/script>", "", html, flags=re.S)


def stat(html, name):
    m = re.search(r'data-stat="' + re.escape(name) + r'"[^>]*>([^<]*)<', html)
    assert m, f"stat {name} not found"
    return m.group(1).strip()


@pytest.fixture(scope="module")
def mixed_rows():
    return [
        make_row(1),
        make_row(2, decision="human_review", label="human_review", policy_clause="P9", rule_id="P9",
                 rule_decision="human_review", needs_review="1", review_reason="checker_human_review",
                 route="human_review", customer_narrative="Charged twice."),
        make_row(3, decision="escalate_fraud", label="escalate_fraud", policy_clause="P3", rule_id="P3",
                 rule_decision="escalate_fraud", checker_retry="1"),
        make_row(4, decision="auto_credit", label="request_info", policy_clause="P6", rule_id="P7",
                 rule_decision="request_info", checker_agrees="0", checker_retry="1", is_correct="0",
                 needs_review="1", review_reason="checker_human_review", route="human_review"),
    ]


@pytest.fixture(scope="module")
def mixed_html(tmp_path_factory, mixed_rows):
    tmp = tmp_path_factory.mktemp("mixed")
    return build(tmp, mixed_rows, summary={"run_id": RUN_ID, "region": "us-east-1", "review_threshold": 0.7})


# ----------------------------------------------------------------------- theme


def test_theme_colors_are_hex_and_complete():
    for name in ["INK", "TEXT", "MUTED", "LINE", "BG", "CARD", "ACCENT", "SUCCESS", "WARNING", "DANGER"]:
        assert HEX.match(getattr(theme, name)), name
    assert len(set(theme.DECISION_COLORS)) == 5
    assert set(theme.DECISION_COLORS) == set(DECISIONS)
    assert len(set(theme.DECISION_COLORS.values())) == 5
    assert all(HEX.match(c) for c in theme.DECISION_COLORS.values())
    assert "Inter" in theme.FONT_STACK and "sans-serif" in theme.FONT_STACK
    assert "monospace" in theme.MONO_STACK


def test_theme_decision_color_falls_back_for_unknown_decisions():
    assert HEX.match(theme.decision_color("something_new"))
    assert theme.decision_color("auto_credit") == theme.DECISION_COLORS["auto_credit"]


def test_design_doc_lists_the_palette_and_fonts():
    text = (ROOT / "docs" / "design.md").read_text(encoding="utf-8")
    for color in [theme.INK, theme.TEXT, theme.MUTED, theme.LINE, theme.BG, theme.CARD, theme.ACCENT,
                  theme.SUCCESS, theme.WARNING, theme.DANGER, *theme.DECISION_COLORS.values()]:
        assert color in text, color
    assert "Inter" in text
    assert "\u2014" not in text


# ----------------------------------------------------------------------- header and KPIs


def test_header_shows_run_model_region_date_and_mode(mixed_html):
    page = page_text(mixed_html)
    head = page.split('id="overview"')[0]
    for text in [RUN_ID, "us.amazon.ergo-1.0", "us-east-1", "Dec 11, 2026", "05:03 UTC", "Tools on"]:
        assert text in head, text


def test_header_mode_no_tools(tmp_path):
    html = build(tmp_path, [make_row(1, tools_mode="single_shot")])
    assert "No tools" in page_text(html).split('id="overview"')[0]


def test_header_without_region_does_not_invent_one(tmp_path):
    html = build(tmp_path, [make_row(1)])
    head = page_text(html).split('id="overview"')[0]
    assert "us-east-1" not in head


def test_kpi_cards(mixed_html):
    assert stat(mixed_html, "kpi-accuracy") == "75%"
    assert stat(mixed_html, "kpi-cases") == "4"
    assert stat(mixed_html, "kpi-total-cost") == "$0.0160"
    assert stat(mixed_html, "kpi-cost-per-case") == "$0.00400"
    assert stat(mixed_html, "kpi-latency") == "3,000 ms / 3,000 ms"
    assert stat(mixed_html, "kpi-review") == "2"
    assert stat(mixed_html, "kpi-checker") == "75%"
    assert stat(mixed_html, "kpi-valid") == "100%"
    page = page_text(mixed_html)
    for label in ["Key numbers", "Accuracy", "Total cost", "Cost per case", "Latency p50 / p95", "To review",
                  "Checker agreement", "JSON validity"]:
        assert label in page, label


def test_sections_and_navigation(mixed_html):
    for name in ["overview", "decisions", "rules", "checker", "cost-latency", "cases"]:
        assert f'id="{name}"' in mixed_html, name
        assert f'href="#{name}"' in mixed_html, name


# ----------------------------------------------------------------------- rules


def test_rule_breakdown_counts_and_order(mixed_rows):
    rows = [make_row(i, rule_id=r) for i, r in enumerate(["P10", "P2", "P1", "P2"])]
    with tempfile.TemporaryDirectory() as d:
        export = write_export(pathlib.Path(d), rows)
        run = pick_run(load_runs(str(export)), None)
        out = rule_breakdown(run)
    assert [r["rule"] for r in out] == ["P1", "P2", "P10"]
    assert [r["cases"] for r in out] == [1, 2, 1]
    assert out[1]["correct"] == 2 and out[1]["labeled"] == 2


def test_rule_breakdown_routes(tmp_path, mixed_rows):
    export = write_export(tmp_path, mixed_rows)
    run = pick_run(load_runs(str(export)), None)
    by_rule = {r["rule"]: r for r in rule_breakdown(run)}
    assert by_rule["P9"]["to_review"] == 1 and by_rule["P9"]["accepted"] == 0
    assert by_rule["P7"]["to_review"] == 1 and by_rule["P7"]["correct"] == 0
    assert by_rule["P3"]["accepted"] == 1


def test_rule_section_in_html(mixed_html):
    assert 'id="rule-table"' in mixed_html
    for rule in ["P2", "P3", "P7", "P9"]:
        assert f'data-rule="{rule}"' in mixed_html
    assert "chart-rule_breakdown" in mixed_html


def test_rule_breakdown_falls_back_to_policy_clause(tmp_path):
    rows = [make_row(1), make_row(2)]
    for r in rows:
        r.pop("rule_id")
    export = write_export(tmp_path, rows)
    run = pick_run(load_runs(str(export)), None)
    assert [r["rule"] for r in rule_breakdown(run)] == ["P2"]


# ----------------------------------------------------------------------- checker panel


def test_checker_panel_numbers(mixed_html):
    assert stat(mixed_html, "checker-agree-rate") == "75%"
    assert stat(mixed_html, "checker-first-pass") == "2"
    assert stat(mixed_html, "checker-resolved") == "1"
    assert stat(mixed_html, "checker-still") == "1"
    assert stat(mixed_html, "checker-caught") == "1"
    assert stat(mixed_html, "checker-false-alarms") == "1"
    assert stat(mixed_html, "checker-missed") == "0"


def test_checker_panel_when_old_run_has_no_checker_columns(tmp_path):
    rows = [make_row(1), make_row(2)]
    drop = {"extracted_facts", "quote_problems", "rule_decision", "rule_id", "checker_agrees", "checker_retry", "route"}
    for r in rows:
        for k in drop:
            r.pop(k)
    html = build(tmp_path, rows)
    page = page_text(html)
    assert "No checker data" in page
    assert stat(html, "kpi-checker") == "n/a"
    assert 'data-rule=' not in page or "No rule data" in page


# ----------------------------------------------------------------------- case table


def test_case_table_has_one_body_per_case_with_filter_data(mixed_html):
    bodies = re.findall(r'<tbody class="case"([^>]*)>', mixed_html)
    assert len(bodies) == 4
    first = bodies[3]
    for attr in ['data-id="D-1004"', 'data-decision="auto_credit"', 'data-label="request_info"',
                 'data-rule="P7"', 'data-route="human_review"', 'data-match="miss"']:
        assert attr in first, attr
    assert 'data-match="match"' in bodies[0]


def test_case_table_controls(mixed_html):
    for el in ['id="f-search"', 'id="f-decision"', 'id="f-route"', 'id="f-rule"', 'id="f-match"', 'id="case-table"']:
        assert el in mixed_html, el
    for col in ["id", "amount", "label", "decision", "rule", "route", "confidence", "cost", "latency"]:
        assert f'data-sort="{col}"' in mixed_html, col
    page = page_text(mixed_html)
    assert "Review queue" in page and "Mismatches" in page


def test_case_detail_shows_evidence_and_reason(mixed_html):
    detail = mixed_html.split('data-id="D-1002"')[1].split("</tbody>")[0]
    for text in ["Charged twice.", "none provided", "Small amount.", "transaction.amount_usd = 50.0",
                 "history.prior_disputes_90d = 0", "same_order_duplicate"]:
        assert text in detail, text


def test_case_text_is_escaped(tmp_path):
    row = make_row(1, customer_narrative=SCRIPT + " & more", reason="<b>bold</b>")
    html = build(tmp_path, [row])
    assert SCRIPT not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt; &amp; more" in html
    assert "<b>bold</b>" not in html


def test_failed_case_shows_error_and_does_not_crash(tmp_path):
    rows = [make_row(1), make_row(2, decision="", valid_json="0", confidence="", policy_clause="", reason="",
                                    error="ThrottlingException: slow down", cost_usd="", latency_ms="",
                                    needs_review="1", review_reason="invalid_output", is_correct="0",
                                    rule_id="", rule_decision="", checker_agrees="", checker_retry="",
                                    route="", extracted_facts="", evidence="")]
    html = build(tmp_path, rows)
    assert "ThrottlingException: slow down" in html
    assert stat(html, "kpi-valid") == "50%"
    assert stat(html, "kpi-cases") == "2"


def test_empty_run(tmp_path):
    html = build(tmp_path, [], fields=list(make_row(0).keys()))
    page = page_text(html)
    assert "No cases in this run" in page
    assert stat(html, "kpi-cases") == "0"
    assert stat(html, "kpi-accuracy") == "n/a"


def test_minimal_old_run_columns(tmp_path):
    rows = [{"dispute_id": "D-1", "decision": "auto_credit", "label": "auto_credit", "confidence": "0.9"},
            {"dispute_id": "D-2", "decision": "request_info", "label": "human_review", "confidence": "0.5"}]
    html = build(tmp_path, rows)
    assert stat(html, "kpi-accuracy") == "50%"
    assert len(re.findall(r'<tbody class="case"', html)) == 2


def test_unlabeled_run(tmp_path):
    rows = [make_row(1, label=""), make_row(2, label="")]
    html = build(tmp_path, rows)
    assert stat(html, "kpi-accuracy") == "n/a"
    assert 'data-match="none"' in html


# ----------------------------------------------------------------------- self-contained and plain


def test_html_is_offline_and_plain(mixed_html):
    assert "<script src=" not in mixed_html
    # The inlined chart library mentions map tile links in its own code. Only the page markup matters here.
    assert not re.search(r'(src|href)="https?://', page_text(mixed_html))
    assert "<img" not in mixed_html
    assert "@import" not in mixed_html
    page = page_text(mixed_html)
    assert not re.search("[\U0001F300-\U0001FAFF\u2600-\u27BF]", page)
    assert "\u2014" not in page
    assert theme.ACCENT in mixed_html and theme.FONT_STACK.split(",")[0] in mixed_html


def test_mock_banner_stays(tmp_path):
    html = build(tmp_path, [make_row(1, backend="mock", model_id="mock")])
    assert "MOCK RUN" in html


# ----------------------------------------------------------------------- charts and pack use the theme


def test_chart_colors_come_from_the_theme(tmp_path, mixed_rows):
    export = write_export(tmp_path, mixed_rows)
    runs = load_runs(str(export))
    figs = build_figures(runs, runs[-1])
    allowed = set(theme.ALL_COLORS) | {"#ffffff"}
    for key, fig in figs.items():
        assert fig.layout.font.family and "Inter" in fig.layout.font.family, key
        assert fig.layout.font.color == theme.INK, key
        for tr in fig.data:
            color = getattr(getattr(tr, "marker", None), "color", None)
            if isinstance(color, str):
                assert color.lower() in allowed, (key, color)
            if isinstance(color, (list, tuple)):
                assert all(str(c).lower() in allowed for c in color), (key, color)


def test_confusion_chart_marks_misses_apart_from_hits(tmp_path, mixed_rows):
    export = write_export(tmp_path, mixed_rows)
    runs = load_runs(str(export))
    fig = build_figures(runs, runs[-1])["confusion_matrix"]
    assert len(fig.data) == 2


def test_quick_pack_pdf_builds_for_empty_and_normal_runs(tmp_path, mixed_rows):
    from dispute_triage.quickpack import build_pdf

    (tmp_path / "a").mkdir()
    export = write_export(tmp_path / "a", mixed_rows)
    runs = load_runs(str(export))
    assert build_pdf(runs, runs[-1]).startswith(b"%PDF")
    (tmp_path / "b").mkdir()
    export2 = write_export(tmp_path / "b", [], fields=list(make_row(0).keys()))
    runs2 = load_runs(str(export2))
    assert build_pdf(runs2, runs2[-1]).startswith(b"%PDF")


def test_pdf_and_charts_share_one_palette():
    import inspect

    from dispute_triage import quickpack

    src = inspect.getsource(quickpack)
    assert "theme" in src
    for old in ["#1f2937", "#111827", "#f9fafb"]:
        assert old not in src, old


# ----------------------------------------------------------------------- region plumbing


def test_dashboard_command_region_flag_fills_a_missing_region(tmp_path, mixed_rows):
    export = write_export(tmp_path, mixed_rows, summary={"run_id": RUN_ID, "review_threshold": 0.7})
    out = tmp_path / "out"
    code = main(["dashboard", "--export-dir", str(export), "--out-base", str(out),
                 "--policy", str(ROOT / "data" / "policy.md"), "--no-png", "--region", "us-east-1"])
    assert code == 0
    html = (out / "dashboard" / "dashboard.html").read_text(encoding="utf-8")
    assert "us-east-1" in page_text(html).split('id="overview"')[0]


def test_live_style_run_records_the_region_in_the_summary(tmp_path):
    from unittest.mock import patch

    from conftest import FakeBackend, good_json

    args = ["triage", "--input", str(ROOT / "data" / "disputes.csv"), "--policy", str(ROOT / "data" / "policy.md"),
            "--output", str(tmp_path / "results.csv"), "--export-dir", str(tmp_path / "export"),
            "--limit", "2", "--no-dashboard", "--region", "us-west-2", "--no-tools", "--no-checker"]
    with patch("dispute_triage.cli.BedrockBackend", return_value=FakeBackend([good_json()] * 2)):
        assert main(args) == 0
    summary = next((tmp_path / "export" / "summaries").iterdir()) / "run_summary.json"
    assert json.loads(summary.read_text(encoding="utf-8"))["region"] == "us-west-2"


def test_mock_run_summary_has_no_region(tmp_path):
    args = ["triage", "--input", str(ROOT / "data" / "disputes.csv"), "--policy", str(ROOT / "data" / "policy.md"),
            "--output", str(tmp_path / "results.csv"), "--export-dir", str(tmp_path / "export"),
            "--limit", "2", "--no-dashboard", "--mock", "--no-tools"]
    assert main(args) == 0
    summary = next((tmp_path / "export" / "summaries").iterdir()) / "run_summary.json"
    assert "region" not in json.loads(summary.read_text(encoding="utf-8"))
