"""Regression tests for the Quick pack PDF layout."""
import re

from test_pro_ui import make_row, write_export
from dispute_triage.dashboard import load_runs
from dispute_triage.quickpack import _paginate, build_pdf


def _pages(pdf_bytes):
    return len(re.findall(rb"/Type\s*/Page[^s]", pdf_bytes))


def test_long_review_queue_goes_onto_several_pages(tmp_path):
    rows = [make_row(i, needs_review="1", review_reason="low_confidence", confidence="0.5") for i in range(60)]
    export = write_export(tmp_path, rows)
    runs = load_runs(str(export))
    pdf = build_pdf(runs, runs[-1])
    assert _pages(pdf) >= 6  # two chart pages, rules page, at least three queue pages and mismatches


def test_paginate_keeps_every_row_once_and_respects_the_budget():
    cols = [("Case", "dispute_id", 0, 0.5), ("Reason", "reason", 20, 0.5)]
    rows = [{"dispute_id": f"D-{i}", "reason": "word " * (i % 7 + 1)} for i in range(50)]
    pages = _paginate(rows, cols, budget=0.5)
    assert sum(len(p) for p in pages) == 50
    assert [r["dispute_id"] for p in pages for r in p] == [r["dispute_id"] for r in rows]
    assert all(p for p in pages)
    assert len(pages) > 1


def test_paginate_empty_input_gives_one_empty_page():
    assert _paginate([], [("Case", "dispute_id", 0, 1.0)], budget=0.5) == [[]]
