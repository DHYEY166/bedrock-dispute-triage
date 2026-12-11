"""Cheap interactive touches in the static HTML dashboard: rule chips and a clickable confusion matrix."""
import os
import re
from pathlib import Path

import pytest

from dispute_triage.dashboard import generate_dashboard, load_runs, pick_run, rule_breakdown

from ui_helpers import make_row
from test_pro_ui import write_export


def rows():
    spec = [("auto_credit", "auto_credit", "P2"), ("auto_credit", "auto_credit", "P2"),
            ("human_review", "auto_credit", "P8"), ("human_review", "human_review", "P8"),
            ("escalate_fraud", "escalate_fraud", "P3"), ("request_info", "request_info", "P7")]
    return [make_row(i, decision=d, label=l, rule_id=r, rule_decision=d, route="accept" if d == l else "human_review",
                     needs_review="0" if d == l else "1", policy_clause=r, is_correct="1" if d == l else "0")
            for i, (d, l, r) in enumerate(spec)]


@pytest.fixture(scope="module")
def page(tmp_path_factory):
    root = tmp_path_factory.mktemp("dash")
    export = write_export(root, rows())
    out = root / "dash"
    res = generate_dashboard(str(export), out_dir=str(out), png=False)
    return Path(res["html"])


def test_there_is_one_chip_per_rule_with_its_case_count(page):
    html = page.read_text(encoding="utf-8")
    assert 'id="rule-chips"' in html
    for r in [("P2", 2), ("P8", 2), ("P3", 1), ("P7", 1)]:
        assert re.search(rf'<button type="button" class="chip" data-rule="{r[0]}"[^>]*>\s*{r[0]}\s*<span[^>]*>{r[1]}</span>', html), r
    assert html.index('id="rule-chips"') < html.index('id="case-table"')


def test_there_is_a_place_for_the_active_filters_and_a_clear_button(page):
    html = page.read_text(encoding="utf-8")
    assert 'id="active-filters"' in html and 'id="f-reset"' in html


def test_the_script_listens_for_clicks_on_the_confusion_matrix(page):
    html = page.read_text(encoding="utf-8")
    assert "plotly_click" in html and "chart-confusion_matrix" in html


def test_the_existing_dashboard_parts_are_still_there(page):
    html = page.read_text(encoding="utf-8")
    for needle in ('id="case-table"', 'id="rule-table"', 'class="rule-row"', 'data-preset="review"', 'id="f-search"'):
        assert needle in html


def test_the_page_still_works_offline(page):
    html = re.sub(r"<script>.*?</script>", "", page.read_text(encoding="utf-8"), flags=re.S)
    assert not re.search(r'(src|href)="https?://', html)


CHROME = "/usr/bin/google-chrome"


@pytest.fixture(scope="module")
def browser_page(page):
    sync_api = pytest.importorskip("playwright.sync_api")
    if not os.path.exists(CHROME):
        pytest.skip("no Chrome found")
    with sync_api.sync_playwright() as p:
        browser = p.chromium.launch(executable_path=CHROME, args=["--no-sandbox"])
        pg = browser.new_page(viewport={"width": 1400, "height": 900})
        pg.goto("file://" + str(page))
        pg.wait_for_timeout(1200)
        yield pg
        browser.close()


def visible(pg):
    return pg.evaluate("Array.from(document.querySelectorAll('tbody.case')).filter(b => b.style.display !== 'none').length")


def test_clicking_a_rule_chip_filters_the_table_and_clicking_again_clears_it(browser_page):
    pg = browser_page
    pg.click("#f-reset")
    assert visible(pg) == 6
    pg.click('button.chip[data-rule="P8"]')
    assert visible(pg) == 2
    assert "P8" in pg.inner_text("#active-filters")
    pg.click('button.chip[data-rule="P8"]')
    assert visible(pg) == 6


def test_clicking_a_confusion_matrix_cell_filters_by_label_and_decision(browser_page):
    pg = browser_page
    pg.click("#f-reset")
    pg.evaluate("document.getElementById('chart-confusion_matrix').emit('plotly_click', "
                "{points: [{x: 'human_review', y: 'auto_credit'}]})")
    assert visible(pg) == 1
    text = pg.inner_text("#active-filters")
    assert "auto_credit" in text and "human_review" in text
    pg.click("#f-reset")
    assert visible(pg) == 6
    assert pg.inner_text("#active-filters").strip() == ""
