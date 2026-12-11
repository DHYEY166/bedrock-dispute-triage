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

from dispute_triage import theme
from dispute_triage.dashboard import (
    Run,
    build_figures,
    mismatches,
    png_for,
    review_queue,
    rule_breakdown,
)
from dispute_triage.evaluate import predicted

_XLSX_INK = theme.INK.lstrip("#").upper()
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
    fill = PatternFill("solid", fgColor=_XLSX_INK)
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
        wsum.cell(row=1, column=c).fill = PatternFill("solid", fgColor=_XLSX_INK)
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
    wp.cell(row=1, column=1).fill = PatternFill("solid", fgColor=_XLSX_INK)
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
    if v is None:
        return "n/a"
    return f"{v:,.1f} ms" if v < 10 else f"{v:,.0f} ms"


def _pdf_font() -> str:
    """DejaVu Sans ships with matplotlib, so the PDF looks the same on every computer and bold text works."""
    return "DejaVu Sans"


def _box(fig: Any, x: float, y: float, w: float, h: float, face: str = theme.CARD, edge: str = theme.LINE) -> None:
    from matplotlib.patches import FancyBboxPatch

    fig.patches.append(FancyBboxPatch(
        (x, y), w, h, boxstyle="round,pad=0.002,rounding_size=0.006",
        transform=fig.transFigure, facecolor=face, edgecolor=edge, linewidth=0.8))


def _kpi_grid(fig: Any, cards: Sequence[Any], top: float, per_row: int = 4, h: float = 0.075) -> float:
    """Draw KPI cards in rows. Returns the y of the bottom edge."""
    left, right, gap = 0.04, 0.96, 0.012
    w = (right - left - gap * (per_row - 1)) / per_row
    y = top
    for start in range(0, len(cards), per_row):
        for i, (label, value, sub) in enumerate(cards[start:start + per_row]):
            x = left + i * (w + gap)
            _box(fig, x, y - h, w, h)
            fig.text(x + 0.010, y - 0.020, label.upper(), fontsize=6.5, color=theme.MUTED, weight="bold")
            fig.text(x + 0.010, y - 0.050, value, fontsize=13, color=theme.INK, weight="bold")
            fig.text(x + 0.010, y - 0.067, sub, fontsize=6.5, color=theme.MUTED)
        y -= h + gap
    return y + gap


def _kpi_cards(run: Run) -> List[Any]:
    m = run.metrics
    c = m.get("checker")
    checker = (_fmt_pct(c["agree_rate"]), f'{c["first_pass_disagreements"]} retried, {c["still_disagree"]} still disagree') \
        if c else ("n/a", "No checker data")
    return [
        ("Accuracy", _fmt_pct(m["accuracy"]), f'{m["correct"]} of {m["n_labeled"]} labeled cases'),
        ("Cases", str(m["n"]), f'{m["n_labeled"]} with a label'),
        ("Total cost", _fmt_usd(m["cost_total"]), "at list price"),
        ("Cost per case", _fmt_usd(m["cost_per_case"], 5), "at list price"),
        ("Latency p50 / p95", f'{_fmt_ms(m["latency_p50"])} / {_fmt_ms(m["latency_p95"])}', "per case"),
        ("To review", str(m["review_n"]), f'{_fmt_pct(m["review_share"])} of cases'),
        ("Checker agreement", checker[0], checker[1]),
        ("JSON validity", _fmt_pct(m["valid_rate"]), "after at most one repair retry"),
    ]


def _header(fig: Any, run: Run, page_title: str = "Dispute triage dashboard") -> None:
    from matplotlib.lines import Line2D
    from matplotlib.patches import Rectangle

    fig.patches.append(Rectangle((0, 0.985), 1, 0.015, transform=fig.transFigure, facecolor=theme.ACCENT, edgecolor="none"))
    fig.text(0.04, 0.940, page_title, fontsize=17, weight="bold", color=theme.INK)
    fig.text(0.04, 0.914, "Ergo decides. People supervise in Amazon Quick.", fontsize=9, color=theme.MUTED)
    fig.text(0.96, 0.948, f"Run {run.run_id}", fontsize=8, color=theme.INK, ha="right", weight="bold")
    fig.text(0.96, 0.929, f"{run.when}   |   {run.mode}", fontsize=8, color=theme.MUTED, ha="right")
    fig.text(0.96, 0.910, f"Model {run.model}   |   Region {run.region or 'not recorded'}",
             fontsize=8, color=theme.MUTED, ha="right")
    fig.add_artist(Line2D([0.04, 0.96], [0.898, 0.898], transform=fig.transFigure, color=theme.LINE, linewidth=0.8))
    if run.is_mock:
        _box(fig, 0.04, 0.852, 0.92, 0.034, face=theme.WARNING_SOFT, edge=theme.WARNING)
        fig.text(0.05, 0.863, "MOCK RUN. These results come from a simple rule script, not from Amazon Ergo. "
                 "Do not quote them as model results.", fontsize=8, weight="bold", color=theme.WARNING)


def _footer(fig: Any, page: int) -> None:
    fig.text(0.04, 0.022, "Synthetic data only. Costs are list price estimates from the token counts Bedrock returns.",
             fontsize=6.5, color=theme.SUBTLE)
    fig.text(0.96, 0.022, f"Page {page}", fontsize=6.5, color=theme.SUBTLE, ha="right")


def _save(pdf: Any, fig: Any) -> None:
    import matplotlib.pyplot as plt

    _footer(fig, pdf.get_pagecount() + 1)
    pdf.savefig(fig)
    plt.close(fig)


def _chart_image(fig_plotly: Any, tmp_dir: str, name: str) -> Optional[Any]:
    import matplotlib.image as mpimg

    path = os.path.join(tmp_dir, f"{name}.png")
    if not png_for(fig_plotly, path, width=760, height=360):
        return None
    return mpimg.imread(path)


def _place_chart(fig: Any, figs: Mapping[str, Any], key: str, tmp: str, box: Sequence[float]) -> None:
    ax = fig.add_axes(box)
    ax.axis("off")
    img = _chart_image(figs[key], tmp, key) if key in figs else None
    if img is not None:
        ax.imshow(img)


def _style_table_cells(table: Any) -> None:
    for (row_i, _), cell in table.get_celld().items():
        cell.set_edgecolor(theme.LINE)
        cell.get_text().set_color(theme.TEXT)
        if row_i == 0:
            cell.set_facecolor(theme.INK)
            cell.get_text().set_color(theme.CARD)
            cell.get_text().set_weight("bold")
        elif row_i % 2 == 0:
            cell.set_facecolor(theme.SURFACE)
        else:
            cell.set_facecolor(theme.CARD)


def _wrap_lines(text: str, width: int) -> List[str]:
    return textwrap.wrap(text, width) or [""] if width else [text]


def _row_lines(row: Mapping[str, Any], columns: Sequence[Any]) -> int:
    return max(len(_wrap_lines(str(row.get(key, "")), wrap)) for _, key, wrap, _ in columns)


def _paginate(rows: Sequence[Mapping[str, Any]], columns: Sequence[Any], budget: float) -> List[List[Mapping[str, Any]]]:
    """Split rows into pages so that the wrapped rows fit the height budget (axes units)."""
    pages: List[List[Mapping[str, Any]]] = [[]]
    used = 0.0
    for r in rows:
        h = 0.028 * _row_lines(r, columns) + 0.016
        if pages[-1] and used + h > budget:
            pages.append([])
            used = 0.0
        pages[-1].append(r)
        used += h
    return pages


def _table_pages(pdf: Any, run: Run, title: str, columns: Sequence[Any], rows: Sequence[Mapping[str, Any]],
                 empty: str) -> None:
    """columns: (header, key, wrap width in characters or 0, column width as a share of the table)."""
    import matplotlib.pyplot as plt

    height = 0.78 if not run.is_mock else 0.74
    chunks = _paginate(rows, columns, budget=0.93 - 0.036) if rows else [[]]
    for page_no, chunk in enumerate(chunks, 1):
        fig = plt.figure(figsize=(11.69, 8.27))  # A4 landscape
        fig.patch.set_facecolor(theme.CARD)
        suffix = f" (page {page_no} of {len(chunks)})" if len(chunks) > 1 else ""
        _header(fig, run, title + suffix)
        ax = fig.add_axes([0.04, 0.05, 0.92, height])
        ax.axis("off")
        if not chunk:
            ax.text(0.0, 0.95, empty, fontsize=10, color=theme.MUTED, va="top")
        else:
            cell_text = [["\n".join(_wrap_lines(str(r.get(key, "")), wrap)) for _, key, wrap, _ in columns] for r in chunk]
            heights = [0.036] + [0.028 * _row_lines(r, columns) + 0.016 for r in chunk]
            total = sum(heights)
            table = ax.table(cellText=cell_text, colLabels=[c[0] for c in columns], bbox=[0, 1 - total, 1, total],
                             cellLoc="left", colLoc="left", colWidths=[c[3] for c in columns])
            table.auto_set_font_size(False)
            table.set_fontsize(7.5)
            _style_table_cells(table)
            for (row_i, _), cell in table.get_celld().items():
                cell.set_height(heights[row_i])
                cell.PAD = 0.03
        _save(pdf, fig)


def _rules_page(pdf: Any, run: Run) -> None:
    import matplotlib.pyplot as plt

    fig = plt.figure(figsize=(11.69, 8.27))
    fig.patch.set_facecolor(theme.CARD)
    _header(fig, run, "Dispute triage dashboard: rules and checker")
    top = 0.84 if not run.is_mock else 0.80
    c = run.metrics.get("checker")
    if c:
        labeled = bool(c["labeled"])
        na = "n/a"
        cards = [
            ("Agreement with the rules", _fmt_pct(c["agree_rate"]), f'{c["agreed"]} of {c["rows"]} rows'),
            ("Disagreed on first pass", str(c["first_pass_disagreements"]), "one retry each"),
            ("Fixed by the retry", str(c["retries_resolved"]), "agreed after retry"),
            ("Still disagree", str(c["still_disagree"]), "sent to a person"),
            ("Wrong decisions caught", str(c["caught_errors"]) if labeled else na, "sent to a person"),
            ("False alarms", str(c["false_alarms"]) if labeled else na, "right decision, sent to a person"),
            ("Wrong decisions missed", str(c["missed_errors"]) if labeled else na, "accepted by the checker"),
            ("Quote problems", str(c["quote_problems"]), "rows with a bad quote"),
        ]
        bottom = _kpi_grid(fig, cards, top)
    else:
        fig.text(0.04, top - 0.03, "No checker data in this run. Older runs, and runs made with --no-checker, do not have it.",
                 fontsize=9.5, color=theme.MUTED)
        bottom = top - 0.06
    fig.text(0.04, bottom - 0.035, "Cases by policy rule", fontsize=11, weight="bold", color=theme.INK)
    rules = rule_breakdown(run)
    ax = fig.add_axes([0.04, 0.05, 0.92, max(bottom - 0.10, 0.2)])
    ax.axis("off")
    if not rules:
        ax.text(0.0, 0.95, "No rule data in this run.", fontsize=10, color=theme.MUTED, va="top")
    else:
        cell_text = [[r["rule"], r["outcome"] or "n/a", str(r["cases"]),
                      f'{r["correct"]}/{r["labeled"]}' if r["labeled"] else "n/a",
                      str(r["accepted"]), str(r["to_review"])] for r in rules[:14]]
        row_h = 0.048
        total = row_h * (len(cell_text) + 1)
        table = ax.table(cellText=cell_text,
                         colLabels=["Rule", "Rule outcome", "Cases", "Correct", "Accepted", "To a person"],
                         bbox=[0, 1 - total, 1, total], cellLoc="left", colLoc="left")
        table.auto_set_font_size(False)
        table.set_fontsize(9)
        _style_table_cells(table)
        for (_, _), cell in table.get_celld().items():
            cell.set_height(row_h)
            cell.PAD = 0.03
    _save(pdf, fig)


def build_pdf(runs: Sequence[Run], run: Run) -> bytes:
    import tempfile

    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.backends.backend_pdf import PdfPages

    figs = build_figures(runs, run)
    buf = io.BytesIO()
    with matplotlib.rc_context({"font.family": _pdf_font()}), \
            tempfile.TemporaryDirectory() as tmp, PdfPages(buf) as pdf:
        # Page 1: KPIs and four key charts
        fig = plt.figure(figsize=(11.69, 8.27))
        fig.patch.set_facecolor(theme.CARD)
        _header(fig, run)
        bottom = _kpi_grid(fig, _kpi_cards(run), top=0.84 if not run.is_mock else 0.80)
        span = bottom - 0.05
        h = span / 2 - 0.01
        slots = {
            "accuracy_by_decision": [0.04, 0.05 + h + 0.02, 0.45, h],
            "confusion_matrix": [0.51, 0.05 + h + 0.02, 0.45, h],
            "routing_mix": [0.04, 0.05, 0.45, h],
            "confidence_histogram": [0.51, 0.05, 0.45, h],
        }
        for key, box in slots.items():
            _place_chart(fig, figs, key, tmp, box)
        _save(pdf, fig)

        # Page 2: cost, latency, rules, and the trend when there are several runs
        fig = plt.figure(figsize=(11.69, 8.27))
        fig.patch.set_facecolor(theme.CARD)
        _header(fig, run, "Dispute triage dashboard: cost, latency and runs")
        top = 0.84 if not run.is_mock else 0.80
        h = (top - 0.07) / 2 - 0.01
        keys = ["cost_distribution", "latency_distribution", "rule_breakdown"]
        if "run_trend" in figs:
            keys.append("run_trend")
        boxes = [[0.04, top - h, 0.45, h], [0.51, top - h, 0.45, h],
                 [0.04, top - 2 * h - 0.02, 0.45, h], [0.51, top - 2 * h - 0.02, 0.45, h]]
        for key, box in zip(keys, boxes):
            _place_chart(fig, figs, key, tmp, box)
        if "run_trend" not in figs:
            fig.text(0.52, top - 2 * h + 0.03, "Run over run: needs at least two runs in the export folder.",
                     fontsize=9, color=theme.MUTED)
        _save(pdf, fig)

        # Rules and checker
        _rules_page(pdf, run)

        # Review queue
        review_cols = [
            ("Case", "dispute_id", 0, 0.07), ("Amount", "amount_usd", 0, 0.08),
            ("Customer reason", "customer_reason", 20, 0.13), ("Model decision", "decision", 0, 0.11),
            ("Confidence", "confidence", 0, 0.08), ("Clause", "policy_clause", 0, 0.06),
            ("Reason given by model", "reason", 52, 0.35), ("Review reason", "review_reason", 17, 0.12),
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
            ("Case", "dispute_id", 0, 0.08), ("Label", "label", 0, 0.14), ("Model decision", "_pred", 0, 0.14),
            ("Confidence", "confidence", 0, 0.09), ("Clause", "policy_clause", 0, 0.07),
            ("Reason given by model", "reason", 64, 0.48),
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
