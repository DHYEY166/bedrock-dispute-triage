"""The Quick pack: two files to drag into an Amazon Quick Space.

  out/quick_pack/<run_id>/quick_pack.xlsx   sheets: Results, Review queue, Summary, Policy
  out/quick_pack/<run_id>/dashboard.pdf    KPI cards, key charts, review queue

Both are made with openpyxl and matplotlib, so no browser is needed.
"""
from __future__ import annotations

import io
from collections import Counter
import json
import os
import textwrap
from typing import Any, Dict, List, Mapping, Optional, Sequence

from dispute_triage.dashboard import (
    Run,
    all_decisions,
    build_figures,
    mismatches,
    png_for,
    review_queue,
)
from dispute_triage.evaluate import predicted

XLSX_NAME = "quick_pack.xlsx"
PDF_NAME = "dashboard.pdf"

SHEET_RESULTS = "Results"
SHEET_REVIEW = "Review queue"
SHEET_SUMMARY = "Summary"
SHEET_POLICY = "Policy"

_NUMERIC_COLUMNS = {
    "amount_usd", "days_since_transaction", "prior_disputes_90d", "confidence",
    "input_tokens", "output_tokens", "cost_usd", "latency_ms", "attempts",
}


def _typed(column: str, value: Any) -> Any:
    if value is None or value == "":
        return None
    if column in _NUMERIC_COLUMNS:
        try:
            return float(value) if "." in str(value) else int(value)
        except ValueError:
            return value
    return value


def _style_table(ws: Any, headers: Sequence[str], rows: Sequence[Mapping[str, Any]]) -> None:
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    head_font = Font(bold=True, color="FFFFFF")
    fill = PatternFill("solid", fgColor="1F2937")
    for c, h in enumerate(headers, 1):
        cell = ws.cell(row=1, column=c, value=h)
        cell.font = head_font
        cell.fill = fill
        cell.alignment = Alignment(vertical="center")
    for r, row in enumerate(rows, 2):
        for c, h in enumerate(headers, 1):
            ws.cell(row=r, column=c, value=_typed(h, row.get(h, "")))
    ws.freeze_panes = "A2"
    if headers:
        ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{max(1, len(rows) + 1)}"
    for c, h in enumerate(headers, 1):
        longest = max([len(str(h))] + [len(str(row.get(h, ""))) for row in rows[:200]])
        ws.column_dimensions[get_column_letter(c)].width = min(max(10, longest + 2), 60)


def _tool_trace_rows(run: Run) -> List[Dict[str, Any]]:
    """One row per lookup tool call, from the tool trace saved in the run folder."""
    path = os.path.join(run.path, "tool_traces", f"{run.run_id}.json") if getattr(run, "path", "") else ""
    if not path or not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    out: List[Dict[str, Any]] = []
    for dispute_id, entry in data.get("traces", {}).items():
        steps = entry.get("tool_calls", []) if isinstance(entry, dict) else entry
        for st in steps:
            out.append({
                "dispute_id": dispute_id,
                "tool_turn": st.get("turn", ""),
                "tool": st.get("tool", ""),
                "input": json.dumps(st.get("input", {}), sort_keys=True),
                "status": st.get("status", ""),
                "output": json.dumps(st.get("output", {}), sort_keys=True)[:1000],
            })
    return out


def build_xlsx(run: Run, policy_text: str) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font

    wb = Workbook()
    ws = wb.active
    ws.title = SHEET_RESULTS
    headers = list(run.rows[0].keys()) if run.rows else ["run_id"]
    _style_table(ws, headers, run.rows)

    queue = review_queue(run)
    wq = wb.create_sheet(SHEET_REVIEW)
    q_headers = [h for h in headers if h not in {"is_correct"}]
    if queue:
        _style_table(wq, q_headers, queue)
    else:
        wq.cell(row=1, column=1, value="No cases were flagged for review in this run.")

    m = run.metrics
    wsum = wb.create_sheet(SHEET_SUMMARY)
    summary_rows: List[List[Any]] = [
        ["run_id", run.run_id],
        ["run_timestamp_utc", run.timestamp],
        ["backend", run.backend],
        ["model_id", run.model],
        ["mock_run", "yes" if run.is_mock else "no"],
        ["cases", m["n"]],
        ["labeled_cases", m["n_labeled"]],
        ["correct", m["correct"]],
        ["accuracy", None if m["accuracy"] is None else round(m["accuracy"], 4)],
        ["json_validity", None if m["valid_rate"] is None else round(m["valid_rate"], 4)],
        ["review_threshold", run.threshold],
        ["review_queue_cases", m["review_n"]],
        ["total_cost_usd_list_price", None if m["cost_total"] is None else round(m["cost_total"], 6)],
        ["cost_per_case_usd_list_price", None if m["cost_per_case"] is None else round(m["cost_per_case"], 6)],
        ["latency_p50_ms", m["latency_p50"]],
        ["latency_p95_ms", m["latency_p95"]],
    ]
    for d, n in sorted(Counter(str(r.get("decision", "")) for r in run.rows).items()):
        summary_rows.append([f"decision_count_{d}", n])
    from dispute_triage.evaluate import tool_usage_stats

    t = tool_usage_stats(run.rows)
    summary_rows.append(["tools_mode", ", ".join(t["modes"])])
    summary_rows.append(["tool_calls_total", t["tool_calls_total"]])
    summary_rows.append(["tool_calls_per_case_mean", None if t["tool_calls_mean"] is None else round(t["tool_calls_mean"], 2)])
    summary_rows.append(["cases_with_tool_calls", t["cases_with_tools"]])
    summary_rows.append(["cases_that_hit_tool_turn_limit", t["cap_hits"]])
    for name, c in sorted(t["tool_frequency"].items(), key=lambda kv: (-kv[1], kv[0])):
        summary_rows.append([f"cases_using_{name}", c])
    wsum.cell(row=1, column=1, value="metric").font = Font(bold=True, color="FFFFFF")
    wsum.cell(row=1, column=2, value="value").font = Font(bold=True, color="FFFFFF")
    from openpyxl.styles import PatternFill

    for c in (1, 2):
        wsum.cell(row=1, column=c).fill = PatternFill("solid", fgColor="1F2937")
    for i, (k, v) in enumerate(summary_rows, 2):
        wsum.cell(row=i, column=1, value=k)
        wsum.cell(row=i, column=2, value=v)
    wsum.freeze_panes = "A2"
    wsum.column_dimensions["A"].width = 34
    wsum.column_dimensions["B"].width = 30

    wt = wb.create_sheet("Tool trace")
    trace_rows = _tool_trace_rows(run)
    if trace_rows:
        _style_table(wt, list(trace_rows[0].keys()), trace_rows)
    else:
        wt.cell(row=1, column=1, value="No tool trace for this run (single-shot mode, or the trace file is missing).")

    wp = wb.create_sheet(SHEET_POLICY)
    wp.cell(row=1, column=1, value="policy (one line per row)").font = Font(bold=True, color="FFFFFF")
    wp.cell(row=1, column=1).fill = PatternFill("solid", fgColor="1F2937")
    for i, line in enumerate(policy_text.splitlines(), 2):
        wp.cell(row=i, column=1, value=line if line else None)
    wp.freeze_panes = "A2"
    wp.column_dimensions["A"].width = 120

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# --------------------------------------------------------------------------- pdf


def _fmt_pct(v: Optional[float]) -> str:
    return "n/a" if v is None else f"{v:.0%}"


def _fmt_usd(v: Optional[float], digits: int = 4) -> str:
    return "n/a" if v is None else "$" + f"{v:.{digits}f}"


def _fmt_ms(v: Optional[float]) -> str:
    return "n/a" if v is None else f"{v:,.0f} ms"


def _kpi_strip(fig: Any, run: Run, top: float) -> None:
    from matplotlib.patches import FancyBboxPatch

    m = run.metrics
    cards = [
        ("ACCURACY", _fmt_pct(m["accuracy"]), f'{m["correct"]} of {m["n_labeled"]} labeled'),
        ("JSON VALIDITY", _fmt_pct(m["valid_rate"]), "after at most one retry"),
        ("COST PER CASE", _fmt_usd(m["cost_per_case"], 5), "list price"),
        ("TOTAL COST", _fmt_usd(m["cost_total"]), "list price"),
        ("TO REVIEW", _fmt_pct(m["review_share"]), f'{m["review_n"]} of {m["n"]} cases'),
        ("LATENCY P50 / P95", f'{_fmt_ms(m["latency_p50"])} / {_fmt_ms(m["latency_p95"])}', "per case"),
    ]
    n = len(cards)
    left, right, gap = 0.04, 0.96, 0.012
    w = (right - left - gap * (n - 1)) / n
    h = 0.11
    for i, (label, value, sub) in enumerate(cards):
        x = left + i * (w + gap)
        fig.patches.append(FancyBboxPatch(
            (x, top - h), w, h, boxstyle="round,pad=0.004,rounding_size=0.008",
            transform=fig.transFigure, facecolor="white", edgecolor="#e5e7eb", linewidth=1))
        fig.text(x + 0.01, top - 0.025, label, fontsize=7.5, color="#6b7280", weight="bold")
        fig.text(x + 0.01, top - 0.065, value, fontsize=13, color="#111827", weight="bold")
        fig.text(x + 0.01, top - 0.092, sub, fontsize=7, color="#6b7280")


def _header(fig: Any, run: Run, page_title: str = "Dispute triage dashboard") -> None:
    fig.text(0.04, 0.955, page_title, fontsize=20, weight="bold", color="#111827")
    fig.text(0.04, 0.928, "Ergo decides. People supervise in Amazon Quick.", fontsize=10, color="#6b7280")
    fig.text(0.96, 0.955, f"Run {run.run_id}", fontsize=9, color="#6b7280", ha="right")
    fig.text(0.96, 0.935, f"{run.timestamp} (UTC)", fontsize=9, color="#6b7280", ha="right")
    fig.text(0.96, 0.915, f"Backend: {run.backend}   Model: {run.model}   {run.metrics['n']} cases",
             fontsize=9, color="#6b7280", ha="right")
    if run.is_mock:
        from matplotlib.patches import FancyBboxPatch

        fig.patches.append(FancyBboxPatch(
            (0.04, 0.865), 0.92, 0.035, boxstyle="round,pad=0.003,rounding_size=0.006",
            transform=fig.transFigure, facecolor="#fef3c7", edgecolor="#f59e0b", linewidth=1))
        fig.text(0.05, 0.876, "MOCK RUN. These results come from a simple rule script, not from Amazon Ergo. "
                 "Do not quote them as model results.", fontsize=9, weight="bold", color="#78350f")


def _chart_image(fig_plotly: Any, tmp_dir: str, name: str) -> Optional[Any]:
    import matplotlib.image as mpimg

    path = os.path.join(tmp_dir, f"{name}.png")
    if not png_for(fig_plotly, path, width=1000, height=560):
        return None
    return mpimg.imread(path)


def _table_pages(pdf: Any, run: Run, title: str, columns: Sequence[Any], rows: Sequence[Mapping[str, Any]],
                 empty: str, per_page: int = 22) -> None:
    import matplotlib.pyplot as plt

    chunks = [rows[i:i + per_page] for i in range(0, len(rows), per_page)] or [[]]
    for page_no, chunk in enumerate(chunks, 1):
        fig = plt.figure(figsize=(11.69, 8.27))  # A4 landscape
        suffix = f" (page {page_no} of {len(chunks)})" if len(chunks) > 1 else ""
        _header(fig, run, title + suffix)
        ax = fig.add_axes([0.04, 0.05, 0.92, 0.78 if not run.is_mock else 0.76])
        ax.axis("off")
        if not chunk:
            ax.text(0.0, 0.95, empty, fontsize=11, color="#6b7280", va="top")
        else:
            cell_text = []
            for r in chunk:
                line = []
                for _, key, width in columns:
                    text = str(r.get(key, ""))
                    line.append("\n".join(textwrap.wrap(text, width)) if width else text)
                cell_text.append(line)
            table = ax.table(cellText=cell_text, colLabels=[c[0] for c in columns], loc="upper left",
                             cellLoc="left", colLoc="left")
            table.auto_set_font_size(False)
            table.set_fontsize(8)
            table.scale(1, 1.0)
            for (row_i, _), cell in table.get_celld().items():
                cell.set_edgecolor("#e5e7eb")
                if row_i == 0:
                    cell.set_facecolor("#1f2937")
                    cell.get_text().set_color("white")
                    cell.get_text().set_weight("bold")
                elif row_i % 2 == 0:
                    cell.set_facecolor("#f9fafb")
            # Let rows grow with wrapped text.
            for (row_i, _), cell in table.get_celld().items():
                lines = cell.get_text().get_text().count("\n") + 1
                cell.set_height(0.035 * lines + 0.012)
        pdf.savefig(fig)
        plt.close(fig)


def build_pdf(runs: Sequence[Run], run: Run) -> bytes:
    import tempfile

    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.backends.backend_pdf import PdfPages

    figs = build_figures(runs, run)
    buf = io.BytesIO()
    with tempfile.TemporaryDirectory() as tmp, PdfPages(buf) as pdf:
        # Page 1: KPIs and four key charts
        fig = plt.figure(figsize=(11.69, 8.27))
        _header(fig, run)
        _kpi_strip(fig, run, top=0.85 if run.is_mock else 0.90)
        slots = {
            "accuracy_by_decision": [0.04, 0.39, 0.45, 0.32],
            "confusion_matrix": [0.51, 0.39, 0.45, 0.32],
            "routing_mix": [0.04, 0.04, 0.45, 0.32],
            "confidence_histogram": [0.51, 0.04, 0.45, 0.32],
        }
        for key, box in slots.items():
            img = _chart_image(figs[key], tmp, key)
            ax = fig.add_axes(box)
            ax.axis("off")
            if img is not None:
                ax.imshow(img)
        pdf.savefig(fig)
        plt.close(fig)

        # Page 2: cost, latency, and trend when there are several runs
        fig = plt.figure(figsize=(11.69, 8.27))
        _header(fig, run, "Dispute triage dashboard: cost, latency and runs")
        keys = ["cost_distribution", "latency_distribution"]
        if "run_trend" in figs:
            keys.append("run_trend")
        boxes = [[0.04, 0.46, 0.45, 0.36], [0.51, 0.46, 0.45, 0.36], [0.04, 0.05, 0.45, 0.36]]
        for key, box in zip(keys, boxes):
            img = _chart_image(figs[key], tmp, key)
            ax = fig.add_axes(box)
            ax.axis("off")
            if img is not None:
                ax.imshow(img)
        if "run_trend" not in figs:
            fig.text(0.51, 0.22, "Run over run: needs at least two runs in the export folder.",
                     fontsize=10, color="#6b7280")
        pdf.savefig(fig)
        plt.close(fig)

        # Review queue
        review_cols = [
            ("Case", "dispute_id", 0), ("Amount (USD)", "amount_usd", 0), ("Customer reason", "customer_reason", 18),
            ("Model decision", "decision", 0), ("Confidence", "confidence", 0), ("Clause", "policy_clause", 0),
            ("Reason given by model", "reason", 48), ("Review reason", "review_reason", 16),
        ]
        _table_pages(pdf, run, "Review queue", review_cols, review_queue(run),
                     "No cases were flagged for review in this run.")

        # Mismatches
        mm = []
        for r in mismatches(run):
            d = dict(r)
            d["_pred"] = predicted(d)
            mm.append(d)
        mm_cols = [
            ("Case", "dispute_id", 0), ("Label", "label", 0), ("Model decision", "_pred", 0),
            ("Confidence", "confidence", 0), ("Clause", "policy_clause", 0),
            ("Reason given by model", "reason", 60),
        ]
        _table_pages(pdf, run, "Mismatches", mm_cols, mm, "Every labeled case matched its label.")
    return buf.getvalue()


def build_quick_pack(base: str, run: Run, runs: Sequence[Run], policy_text: str) -> Dict[str, str]:
    """Write the two pack files. Returns {"dir", "xlsx", "pdf"} paths."""
    pack_dir = os.path.join(base, "quick_pack", run.run_id)
    os.makedirs(pack_dir, exist_ok=True)
    xlsx_path = os.path.join(pack_dir, XLSX_NAME)
    pdf_path = os.path.join(pack_dir, PDF_NAME)
    with open(xlsx_path, "wb") as f:
        f.write(build_xlsx(run, policy_text))
    with open(pdf_path, "wb") as f:
        f.write(build_pdf(runs, run))
    return {"dir": pack_dir, "xlsx": xlsx_path, "pdf": pdf_path}


def pack_s3_files(pack: Mapping[str, str], run_id: str) -> Dict[str, bytes]:
    files = {}
    for name in (XLSX_NAME, PDF_NAME):
        with open(pack["xlsx" if name == XLSX_NAME else "pdf"], "rb") as f:
            files[f"quick_pack/run_id={run_id}/{name}"] = f.read()
    return files
