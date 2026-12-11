"""Two display details of the live result in Try a case."""
import re
from pathlib import Path

from dispute_triage import live, ui_core
from dispute_triage.policy_engine import load_rules
from dispute_triage.webapp import render, style

from conftest import RoutedBackend

ROOT = Path(__file__).resolve().parent.parent
POLICY = (ROOT / "data" / "policy.md").read_text(encoding="utf-8")


def result():
    case = ui_core.blank_case()
    case.update({"dispute_id": "playground", "amount_usd": "50", "days_since_transaction": "10",
                 "prior_disputes_90d": "0", "customer_reason": "item_not_received", "three_ds_authenticated": "True",
                 "merchant_evidence": "none provided", "customer_narrative": "It never arrived."})
    return live.run_live(case, RoutedBackend(), POLICY, load_rules()), case


def test_the_rules_say_line_has_no_stray_period_after_the_rule_id():
    res, case = result()
    html = render.live_html(res, case)
    line = re.search(r"Rules say.*?</div>", html).group(0)
    assert res.rule_id in line
    assert not re.search(r"</span>\s*\.", line), line


def test_the_model_id_in_the_cost_card_stays_on_one_line():
    res, case = result()
    html = render.live_html(res, case)
    shown = res.model_id.replace("-", "&#8209;")
    assert f'class="model-id">{shown}</span>' in html, html[-400:]
    rule = re.search(r"\.model-id\{([^}]*)\}", style.css())
    assert rule, "no .model-id style"
    assert "white-space:nowrap" in rule.group(1).replace(" ", "")
