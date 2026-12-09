"""Dashboard for one or more runs: one offline HTML file, plus PNG charts.

The HTML file holds everything it needs. The Plotly JavaScript is inlined, so it
opens with no internet connection. The PNG charts are for a Quick Space or a blog post.
"""
from __future__ import annotations

import csv
import html
import json
import contextlib
import os
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from dispute_triage.evaluate import _truthy, percentile, predicted
from dispute_triage.export import DEFAULT_REVIEW_THRESHOLD
from dispute_triage.schema import DECISIONS

# Colors. The first five are fixed per decision so every chart uses the same color.
PALETTE = ["#2563eb", "#0d9488", "#d97706", "#7c3aed", "#db2777", "#475569", "#65a30d"]
LABEL_COLOR = "#94a3b8"
GRID = "#e5e7eb"
TEXT = "#111827"


def _num(v: Any) -> Optional[float]:
    if v is None or str(v).strip() == "":
        return None
    try:
        return float(v)
    except ValueError:
        return None


def _esc(v: Any) -> str:
    return html.escape("" if v is None else str(v))


def decision_colors(decisions: Sequence[str]) -> Dict[str, str]:
    return {d: PALETTE[i % len(PALETTE)] for i, d in enumerate(decisions)}


# --------------------------------------------------------------------------- runs


@dataclass
class Run:
    run_id: str
    timestamp: str
    rows: List[Dict[str, str]]
    threshold: float = DEFAULT_REVIEW_THRESHOLD
    metrics: Dict[str, Any] = field(default_factory=dict)
    path: str = ""  # folder of this run, for example .../results/run_id=...

    @property
    def is_mock(self) -> bool:
        return any(str(r.get("backend", "")).lower() == "mock" for r in self.rows)

    @property
    def backend(self) -> str:
        return ", ".join(sorted({str(r.get("backend", "")) for r in self.rows if r.get("backend")})) or "unknown"

    @property
    def model(self) -> str:
        return ", ".join(sorted({str(r.get("model_id", "")) for r in self.rows if r.get("model_id")})) or "unknown"


def _read_csv(path: str) -> List[Dict[str, str]]:
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def load_runs(base: str) -> List[Run]:
    """Load every run under a run folder. Accepts the folder itself or its `export` subfolder."""
    roots = [base, os.path.join(base, "export")]
    root = next((r for r in roots if os.path.isdir(os.path.join(r, "results"))), None)
    if root is None:
        raise FileNotFoundError(f"no results/ folder under {base}")
    runs: List[Run] = []
    results_dir = os.path.join(root, "results")
    for name in sorted(os.listdir(results_dir)):
        path = os.path.join(results_dir, name, "results.csv")
        if not name.startswith("run_id=") or not os.path.exists(path):
            continue
        run_id = name[len("run_id="):]
        rows = _read_csv(path)
        threshold = DEFAULT_REVIEW_THRESHOLD
        summary = os.path.join(root, "summaries", name, "run_summary.json")
        if os.path.exists(summary):
            with open(summary, encoding="utf-8") as f:
                threshold = float(json.load(f).get("review_threshold", threshold))
        ts = rows[0].get("run_timestamp", "") if rows else ""
        runs.append(Run(run_id, ts, rows, threshold, path=os.path.join(results_dir, name)))
    runs.sort(key=lambda r: (r.timestamp, r.run_id))
    for r in runs:
        r.metrics = run_metrics(r)
    return runs


def pick_run(runs: Sequence[Run], run_id: Optional[str]) -> Run:
    if not runs:
        raise ValueError("no runs found")
    if run_id is None:
        return runs[-1]
    for r in runs:
        if r.run_id == run_id:
            return r
    raise ValueError(f"run id {run_id} not found. Available: " + ", ".join(r.run_id for r in runs))


# --------------------------------------------------------------------------- metrics


def _needs_review(row: Mapping[str, Any]) -> bool:
    return _truthy(row.get("needs_review", ""))


def all_decisions(runs: Sequence[Run]) -> List[str]:
    seen = {str(r.get("decision", "")) for run in runs for r in run.rows}
    seen |= {str(r.get("label", "")) for run in runs for r in run.rows if str(r.get("label", "")).strip()}
    seen |= {predicted(dict(r)) for run in runs for r in run.rows}
    ordered = [d for d in DECISIONS if d in seen]
    return ordered + sorted(seen - set(DECISIONS) - {""})


def run_metrics(run: Run) -> Dict[str, Any]:
    rows = run.rows
    n = len(rows)
    labeled = [r for r in rows if str(r.get("label", "")).strip()]
    correct = sum(1 for r in labeled if predicted(dict(r)) == r["label"])
    valid = sum(1 for r in rows if _truthy(r.get("valid_json", "true")))
    costs = [c for c in (_num(r.get("cost_usd")) for r in rows) if c is not None]
    lats = [v for v in (_num(r.get("latency_ms")) for r in rows) if v is not None and v > 0]
    review = sum(1 for r in rows if _needs_review(r))
    return {
        "n": n,
        "n_labeled": len(labeled),
        "correct": correct,
        "accuracy": correct / len(labeled) if labeled else None,
        "valid_rate": valid / n if n else None,
        "cost_total": sum(costs) if costs else None,
        "cost_per_case": sum(costs) / len(costs) if costs else None,
        "review_share": review / n if n else None,
        "review_n": review,
        "latency_p50": percentile(lats, 0.5),
        "latency_p95": percentile(lats, 0.95),
    }


def per_label_accuracy(run: Run, decisions: Sequence[str]) -> List[Tuple[str, int, int]]:
    """[(label, correct, total)] for labels that occur in this run."""
    out = []
    labeled = [r for r in run.rows if str(r.get("label", "")).strip()]
    for d in decisions:
        group = [r for r in labeled if r["label"] == d]
        if group:
            out.append((d, sum(1 for r in group if predicted(dict(r)) == d), len(group)))
    return out


def confusion(run: Run, decisions: Sequence[str]) -> Tuple[List[str], List[str], List[List[int]]]:
    labels = [d for d in decisions if any(r.get("label") == d for r in run.rows)]
    preds = [d for d in decisions if any(predicted(dict(r)) == d for r in run.rows)]
    counts = Counter((r["label"], predicted(dict(r))) for r in run.rows if str(r.get("label", "")).strip())
    return labels, preds, [[counts[(a, b)] for b in preds] for a in labels]


def routing_mix(run: Run, decisions: Sequence[str]) -> Tuple[List[int], List[int]]:
    pred = Counter(str(r.get("decision", "")) for r in run.rows)
    lab = Counter(str(r.get("label", "")) for r in run.rows if str(r.get("label", "")).strip())
    return [pred[d] for d in decisions], [lab[d] for d in decisions]


def review_queue(run: Run) -> List[Dict[str, str]]:
    return [r for r in run.rows if _needs_review(r)]


def mismatches(run: Run) -> List[Dict[str, str]]:
    return [r for r in run.rows if str(r.get("label", "")).strip() and predicted(dict(r)) != r["label"]]


# --------------------------------------------------------------------------- charts


def _no_data(fig: Any, text: str) -> None:
    """A blank panel with a message, and no axes to misread."""
    fig.add_annotation(text=text, showarrow=False, x=0.5, y=0.5, xref="paper", yref="paper",
                       font=dict(size=14, color="#6b7280"))
    fig.update_xaxes(visible=False)
    fig.update_yaxes(visible=False)


def _base_layout(fig: Any, title: str, height: int = 360) -> Any:
    fig.update_layout(
        title=dict(text=title, font=dict(size=15, color=TEXT), x=0.01, xanchor="left"),
        template="plotly_white",
        height=height,
        margin=dict(l=60, r=24, t=56, b=56),
        font=dict(family="Inter, -apple-system, Segoe UI, Roboto, Helvetica, Arial, sans-serif", size=12, color=TEXT),
        paper_bgcolor="white",
        plot_bgcolor="white",
        legend=dict(orientation="h", yanchor="bottom", y=1.0, xanchor="right", x=1.0),
    )
    fig.update_xaxes(gridcolor=GRID, zeroline=False)
    fig.update_yaxes(gridcolor=GRID, zeroline=False)
    return fig


def build_figures(runs: Sequence[Run], run: Run) -> Dict[str, Any]:
    import plotly.graph_objects as go

    decisions = all_decisions([run])
    colors = decision_colors(decisions)
    figs: Dict[str, Any] = {}

    # Accuracy by decision (by label)
    pla = per_label_accuracy(run, decisions)
    fig = go.Figure()
    if pla:
        fig.add_bar(
            x=[p[0] for p in pla],
            y=[p[1] / p[2] for p in pla],
            text=[f"{p[1]}/{p[2]}" for p in pla],
            textposition="outside",
            marker_color=[colors.get(p[0], PALETTE[-1]) for p in pla],
            hovertemplate="%{x}<br>accuracy %{y:.0%}<br>%{text}<extra></extra>",
        )
    else:
        fig.add_annotation(text="No labeled rows in this run", showarrow=False, x=0.5, y=0.5, xref="paper", yref="paper")
    fig.update_yaxes(range=[0, 1.15], tickformat=".0%", title="accuracy")
    figs["accuracy_by_decision"] = _base_layout(fig, "Accuracy by label")

    # Confusion matrix
    labels, preds, z = confusion(run, decisions)
    fig = go.Figure()
    if labels and preds:
        fig.add_heatmap(
            z=z, x=preds, y=labels,
            text=[[str(v) for v in row] for row in z], texttemplate="%{text}",
            colorscale=[[0, "#eff6ff"], [1, "#1d4ed8"]], showscale=False,
            hovertemplate="label %{y}<br>model %{x}<br>%{z} cases<extra></extra>",
        )
        fig.update_yaxes(autorange="reversed", title="label")
        fig.update_xaxes(title="model decision")
    else:
        fig.add_annotation(text="No labeled rows in this run", showarrow=False, x=0.5, y=0.5, xref="paper", yref="paper")
    figs["confusion_matrix"] = _base_layout(fig, "Confusion matrix")

    # Routing mix
    pred_counts, lab_counts = routing_mix(run, decisions)
    fig = go.Figure()
    fig.add_bar(name="Model decision", x=decisions, y=pred_counts, marker_color="#2563eb")
    if any(lab_counts):
        fig.add_bar(name="Label", x=decisions, y=lab_counts, marker_color=LABEL_COLOR)
    fig.update_layout(barmode="group")
    fig.update_yaxes(title="cases", rangemode="tozero")
    figs["routing_mix"] = _base_layout(fig, "Routing mix: model decision vs label")

    # Cost distribution
    costs = [c for c in (_num(r.get("cost_usd")) for r in run.rows) if c is not None]
    fig = go.Figure()
    if costs:
        fig.add_histogram(x=costs, marker_color="#0d9488", nbinsx=min(20, max(5, len(costs) // 2)))
        fig.update_xaxes(title="cost per case (USD)", tickprefix="$")
        fig.update_yaxes(title="cases")
    else:
        _no_data(fig, "No cost data in this run")
    figs["cost_distribution"] = _base_layout(fig, "Cost per case")

    # Latency distribution
    lats = [v for v in (_num(r.get("latency_ms")) for r in run.rows) if v is not None and v > 0]
    fig = go.Figure()
    if lats:
        fig.add_histogram(x=lats, marker_color="#7c3aed", nbinsx=min(20, max(5, len(lats) // 2)))
        p50, p95 = percentile(lats, 0.5), percentile(lats, 0.95)
        for v, name, dash in ((p50, "p50", "dash"), (p95, "p95", "dot")):
            fig.add_vline(x=v, line=dict(color="#111827", dash=dash, width=1.5),
                          annotation_text=f"{name} {v:,.0f} ms", annotation_position="top")
        fig.update_xaxes(title="latency (ms)")
        fig.update_yaxes(title="cases")
    else:
        _no_data(fig, "No latency data in this run")
    figs["latency_distribution"] = _base_layout(fig, "Latency per case")

    # Confidence histogram with threshold
    conf = [c for c in (_num(r.get("confidence")) for r in run.rows) if c is not None]
    fig = go.Figure()
    if conf:
        fig.add_histogram(x=conf, marker_color="#d97706", xbins=dict(start=0, end=1.0001, size=0.05))
        fig.add_vline(x=run.threshold, line=dict(color="#dc2626", dash="dash", width=2),
                      annotation_text=f"review threshold {run.threshold:g}", annotation_position="top left")
        fig.update_xaxes(title="confidence", range=[0, 1.02])
        fig.update_yaxes(title="cases")
    else:
        _no_data(fig, "No confidence values in this run")
    figs["confidence_histogram"] = _base_layout(fig, "Confidence")

    # Tool usage: tool calls per case, and how many cases used each lookup tool
    agent_rows = [r for r in run.rows if str(r.get("tools_mode", "")) == "agent"]
    fig = go.Figure()
    if agent_rows:
        ids = [str(r.get("dispute_id", "")) for r in agent_rows]
        calls = [int(_num(r.get("tool_calls")) or 0) for r in agent_rows]
        fig.add_bar(x=ids, y=calls, marker_color="#0891b2", name="tool calls",
                    hovertemplate="%{x}<br>%{y} tool calls<extra></extra>")
        fig.update_yaxes(title="lookup tool calls", rangemode="tozero", dtick=1)
        fig.update_xaxes(title="case", tickangle=-60)
    else:
        _no_data(fig, "Single-shot run (--no-tools): the model called no lookup tools")
    figs["tool_calls_per_case"] = _base_layout(fig, "Tool calls per case")

    fig = go.Figure()
    freq: Dict[str, int] = {}
    for r in agent_rows:
        for t in str(r.get("tools_used", "")).split(";"):
            t = t.strip()
            if t:
                freq[t] = freq.get(t, 0) + 1
    if freq:
        names = sorted(freq, key=lambda k: (-freq[k], k))
        fig.add_bar(x=names, y=[freq[k] for k in names], marker_color="#0891b2",
                    text=[str(freq[k]) for k in names], textposition="outside",
                    hovertemplate="%{x}<br>%{y} cases<extra></extra>")
        fig.update_yaxes(title="cases that used the tool", rangemode="tozero")
    else:
        _no_data(fig, "Single-shot run (--no-tools): the model called no lookup tools")
    figs["tools_used_frequency"] = _base_layout(fig, "Tools used")

    # Run-over-run trend
    if len(runs) >= 2:
        fig = go.Figure()
        xs = [r.timestamp or r.run_id for r in runs]
        series = [
            ("accuracy", "accuracy", "#2563eb"),
            ("JSON validity", "valid_rate", "#0d9488"),
            ("share to review", "review_share", "#dc2626"),
        ]
        for name, key, color in series:
            fig.add_scatter(name=name, x=xs, y=[r.metrics.get(key) for r in runs], mode="lines+markers",
                            line=dict(color=color, width=2), customdata=[r.run_id for r in runs],
                            hovertemplate="%{customdata}<br>%{y:.0%}<extra>" + name + "</extra>")
        fig.update_yaxes(range=[0, 1.05], tickformat=".0%")
        fig.update_xaxes(title="run time (UTC)")
        figs["run_trend"] = _base_layout(fig, "Run over run")

        cost_runs = [r for r in runs if r.metrics.get("cost_total") is not None]
        if len(cost_runs) >= 2:
            fig = go.Figure()
            fig.add_bar(x=[r.timestamp or r.run_id for r in cost_runs],
                        y=[r.metrics["cost_total"] for r in cost_runs], marker_color="#0d9488",
                        customdata=[r.run_id for r in cost_runs],
                        hovertemplate="%{customdata}<br>$%{y:.4f}<extra></extra>")
            fig.update_yaxes(title="total cost (USD)", tickprefix="$")
            figs["run_cost_trend"] = _base_layout(fig, "Total cost per run", height=320)
    return figs


# Loggers that print INFO lines while a PNG is exported (kaleido starts a headless browser).
_NOISY_LOGGERS = ("kaleido", "choreographer", "logistro", "chrome_wrapper")


def silence_chart_logs() -> None:
    """Hide the INFO chatter of the PNG export."""
    import logging
    import warnings

    for name in _NOISY_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)
    warnings.filterwarnings("ignore", message="The kopts argument is ignored")


@contextlib.contextmanager
def kaleido_session():
    """Keep one headless browser open for all PNG exports in the block, instead of one per chart."""
    silence_chart_logs()
    try:
        import kaleido
    except Exception:
        yield
        return
    started = False
    try:
        kaleido.start_sync_server(silence_warnings=True)
        started = True
    except Exception:
        pass
    try:
        yield
    finally:
        if started:
            try:
                kaleido.stop_sync_server(silence_warnings=True)
            except Exception:
                pass


def png_for(fig: Any, path: str, width: int = 1100, height: int = 620) -> bool:
    """Write a PNG. Try kaleido first, then matplotlib. Return True on success."""
    try:
        fig.write_image(path, width=width, height=height, scale=2)
        return True
    except Exception:
        pass
    try:
        _mpl_fallback(fig, path, width, height)
        return True
    except Exception:
        return False


def _mpl_fallback(fig: Any, path: str, width: int, height: int) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    mfig, ax = plt.subplots(figsize=(width / 100, height / 100), dpi=150)
    title = fig.layout.title.text or ""
    for trace in fig.data:
        kind = trace.type
        if kind == "bar":
            ax.bar([str(x) for x in trace.x], [float(v) for v in trace.y], label=trace.name or "")
        elif kind == "heatmap":
            ax.imshow(trace.z, cmap="Blues", aspect="auto")
            ax.set_xticks(range(len(trace.x)), [str(x) for x in trace.x], rotation=20)
            ax.set_yticks(range(len(trace.y)), [str(y) for y in trace.y])
            for i, row in enumerate(trace.z):
                for j, v in enumerate(row):
                    ax.text(j, i, str(v), ha="center", va="center")
        elif kind == "histogram":
            ax.hist([float(v) for v in trace.x], bins=10)
        elif kind == "scatter":
            ax.plot(list(trace.x), list(trace.y), marker="o", label=trace.name or "")
    if any(t.name for t in fig.data):
        ax.legend()
    ax.set_title(title)
    mfig.tight_layout()
    mfig.savefig(path)
    plt.close(mfig)


# --------------------------------------------------------------------------- html

CSS = r"""
:root{--bg:#f6f7f9;--card:#fff;--line:#e5e7eb;--text:#111827;--muted:#6b7280}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--text);font-family:Inter,-apple-system,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;font-size:14px}
.wrap{max-width:1240px;margin:0 auto;padding:24px}
header.top{display:flex;justify-content:space-between;align-items:flex-end;gap:16px;flex-wrap:wrap;margin-bottom:16px}
h1{font-size:24px;margin:0 0 4px}
.sub{color:var(--muted)}
.meta{color:var(--muted);font-size:13px;text-align:right}
.banner{padding:12px 16px;border-radius:8px;margin:0 0 16px;font-weight:600}
.banner.mock{background:#fef3c7;border:1px solid #f59e0b;color:#78350f}
h2.sec{font-size:16px;margin:28px 0 10px}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px}
.kpi{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px 16px}
.kpi .l{color:var(--muted);font-size:12px;text-transform:uppercase;letter-spacing:.04em}
.kpi .v{font-size:26px;font-weight:700;margin-top:6px}
.kpi .s{color:var(--muted);font-size:12px;margin-top:4px}
.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:8px 8px 4px;overflow:hidden}
.card.full{grid-column:1/-1}
@media (max-width:900px){.grid{grid-template-columns:1fr}}
.toolbar{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin:0 0 8px}
.toolbar input,.toolbar select{padding:6px 8px;border:1px solid var(--line);border-radius:6px;font:inherit}
.tablebox{overflow:auto;max-height:520px;border:1px solid var(--line);border-radius:10px;background:var(--card)}
table{border-collapse:collapse;width:100%;font-size:13px}
th,td{padding:8px 10px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}
th{position:sticky;top:0;background:#f3f4f6;cursor:pointer;white-space:nowrap;user-select:none}
th.sorted-asc::after{content:"\25B2";font-size:10px}
th.sorted-desc::after{content:"\25BC";font-size:10px}
td.num{text-align:right;font-variant-numeric:tabular-nums}
.empty{padding:18px;color:var(--muted)}
footer{color:var(--muted);font-size:12px;margin-top:28px}
"""

JS = """
(function(){
  function cellValue(tr, i){ var c = tr.children[i]; if (!c) return ''; var d = c.getAttribute('data-v'); return d !== null ? d : c.textContent.trim(); }
  function cmp(a, b){
    var na = parseFloat(a), nb = parseFloat(b);
    if (a !== '' && b !== '' && !isNaN(na) && !isNaN(nb)) return na - nb;
    return a.localeCompare(b);
  }
  document.querySelectorAll('table.sortable').forEach(function(table){
    table.querySelectorAll('th').forEach(function(th, i){
      th.addEventListener('click', function(){
        var asc = !th.classList.contains('sorted-asc');
        table.querySelectorAll('th').forEach(function(h){ h.classList.remove('sorted-asc','sorted-desc'); });
        th.classList.add(asc ? 'sorted-asc' : 'sorted-desc');
        var body = table.tBodies[0];
        var rows = Array.prototype.slice.call(body.rows);
        rows.sort(function(r1, r2){ var c = cmp(cellValue(r1, i), cellValue(r2, i)); return asc ? c : -c; });
        rows.forEach(function(r){ body.appendChild(r); });
      });
    });
  });
  document.querySelectorAll('[data-filter-for],[data-select-for]').forEach(function(el){
    el.addEventListener(el.tagName === 'SELECT' ? 'change' : 'input', apply);
  });
  function apply(ev){
    var id = ev.target.getAttribute('data-filter-for') || ev.target.getAttribute('data-select-for');
    var table = document.getElementById(id);
    var q = (document.querySelector('[data-filter-for="' + id + '"]') || {value:''}).value.toLowerCase();
    var s = (document.querySelector('[data-select-for="' + id + '"]') || {value:''}).value;
    var shown = 0;
    Array.prototype.forEach.call(table.tBodies[0].rows, function(tr){
      var okText = !q || tr.textContent.toLowerCase().indexOf(q) !== -1;
      var okSel = !s || (tr.getAttribute('data-reason') || '').split(';').indexOf(s) !== -1;
      var show = okText && okSel;
      tr.style.display = show ? '' : 'none';
      if (show) shown++;
    });
    var c = document.querySelector('[data-count-for="' + id + '"]');
    if (c) c.textContent = shown + ' shown';
  }
})();
"""


def _kpi(label: str, value: str, sub: str = "") -> str:
    return (f'<div class="kpi"><div class="l">{_esc(label)}</div><div class="v">{_esc(value)}</div>'
            f'<div class="s">{_esc(sub)}</div></div>')


def _pct(v: Optional[float]) -> str:
    return "n/a" if v is None else f"{v:.0%}"


def _usd(v: Optional[float], digits: int = 4) -> str:
    return "n/a" if v is None else "$" + f"{v:.{digits}f}"


def _ms(v: Optional[float]) -> str:
    return "n/a" if v is None else f"{v:,.0f} ms"


def kpi_cards(run: Run) -> str:
    m = run.metrics
    cards = [
        _kpi("Accuracy", _pct(m["accuracy"]), f'{m["correct"]} of {m["n_labeled"]} labeled cases'),
        _kpi("JSON validity", _pct(m["valid_rate"]), "after at most one repair retry"),
        _kpi("Cost per case", _usd(m["cost_per_case"], 5), "list price"),
        _kpi("Total cost", _usd(m["cost_total"]), "list price"),
        _kpi("To review", _pct(m["review_share"]), f'{m["review_n"]} of {m["n"]} cases'),
        _kpi("Latency p50 / p95", f'{_ms(m["latency_p50"])} / {_ms(m["latency_p95"])}', "per case"),
    ]
    return '<div class="kpis">' + "".join(cards) + "</div>"


def _td(value: Any, numeric: bool = False) -> str:
    cls = ' class="num"' if numeric else ""
    return f'<td{cls} data-v="{_esc(value)}">{_esc(value)}</td>'


def _table(table_id: str, columns: Sequence[Tuple[str, str, bool]], rows: Sequence[Mapping[str, Any]], empty: str) -> str:
    """columns: (header, key, numeric)."""
    if not rows:
        return f'<div class="empty">{_esc(empty)}</div>'
    head = "".join(f"<th>{_esc(h)}</th>" for h, _, _ in columns)
    body = []
    for r in rows:
        reason = str(r.get("review_reason", ""))
        tds = "".join(_td(r.get(k, ""), num) for _, k, num in columns)
        body.append(f'<tr data-reason="{_esc(reason)}">{tds}</tr>')
    return (f'<div class="tablebox"><table class="sortable" id="{table_id}"><thead><tr>{head}</tr></thead>'
            f'<tbody>{"".join(body)}</tbody></table></div>')


REVIEW_COLUMNS = [
    ("Case", "dispute_id", False), ("Amount (USD)", "amount_usd", True), ("Customer reason", "customer_reason", False),
    ("Model decision", "decision", False), ("Confidence", "confidence", True), ("Clause", "policy_clause", False),
    ("Reason given by model", "reason", False), ("Review reason", "review_reason", False),
]
MISMATCH_COLUMNS = [
    ("Case", "dispute_id", False), ("Label", "label", False), ("Model decision", "_pred", False),
    ("Confidence", "confidence", True), ("Clause", "policy_clause", False),
    ("Reason given by model", "reason", False), ("In review queue", "_review", False),
]


def review_section(run: Run) -> str:
    rows = review_queue(run)
    reasons = sorted({x for r in rows for x in str(r.get("review_reason", "")).split(";") if x})
    opts = '<option value="">All review reasons</option>' + "".join(
        f'<option value="{_esc(x)}">{_esc(x)}</option>' for x in reasons)
    toolbar = (
        '<div class="toolbar">'
        '<input type="search" placeholder="Filter rows" data-filter-for="review-table">'
        f'<select data-select-for="review-table">{opts}</select>'
        f'<span class="sub" data-count-for="review-table">{len(rows)} shown</span>'
        '<span class="sub">Click a column header to sort.</span></div>'
    ) if rows else ""
    return toolbar + _table("review-table", REVIEW_COLUMNS, rows, "No cases were flagged for review in this run.")


def mismatch_section(run: Run) -> str:
    rows = []
    for r in mismatches(run):
        d = dict(r)
        d["_pred"] = predicted(d)
        d["_review"] = "yes" if _needs_review(d) else "no"
        rows.append(d)
    if not any(str(r.get("label", "")).strip() for r in run.rows):
        return '<div class="empty">This run has no labels, so there are no mismatches to show.</div>'
    return _table("mismatch-table", MISMATCH_COLUMNS, rows, "Every labeled case matched its label.")


def _chart_div(fig: Any, div_id: str) -> str:
    return fig.to_html(full_html=False, include_plotlyjs=False, div_id=div_id,
                       config={"displaylogo": False, "responsive": True,
                               "modeBarButtonsToRemove": ["lasso2d", "select2d"]})


def render_html(runs: Sequence[Run], run: Run, figs: Mapping[str, Any], plotly_js: str) -> str:
    parts: List[str] = []
    parts.append('<!doctype html><html lang="en"><head><meta charset="utf-8">')
    parts.append('<meta name="viewport" content="width=device-width, initial-scale=1">')
    parts.append(f"<title>Dispute triage dashboard: {_esc(run.run_id)}</title>")
    parts.append(f"<style>{CSS}</style><script>{plotly_js}</scr" + "ipt></head><body><div class=\"wrap\">")
    parts.append(
        '<header class="top"><div><h1>Dispute triage dashboard</h1>'
        '<div class="sub">Ergo decides. People supervise in Amazon Quick.</div></div>'
        f'<div class="meta">Run <b>{_esc(run.run_id)}</b><br>{_esc(run.timestamp)} (UTC)<br>'
        f'Backend: {_esc(run.backend)} &middot; Model: {_esc(run.model)} &middot; {run.metrics["n"]} cases</div></header>'
    )
    if run.is_mock:
        parts.append('<div class="banner mock">MOCK RUN. These results come from a simple rule script, not from '
                     'Amazon Ergo. They only show that the pipeline works. Do not quote them as model results.</div>')
    parts.append('<h2 class="sec">Key numbers</h2>' + kpi_cards(run))
    parts.append('<h2 class="sec">Quality and routing</h2><div class="grid">')
    for key in ("accuracy_by_decision", "confusion_matrix", "routing_mix", "confidence_histogram"):
        parts.append(f'<div class="card">{_chart_div(figs[key], "chart-" + key)}</div>')
    parts.append("</div>")
    parts.append('<h2 class="sec">Tool usage</h2><div class="grid">')
    for key in ("tool_calls_per_case", "tools_used_frequency"):
        parts.append(f'<div class="card">{_chart_div(figs[key], "chart-" + key)}</div>')
    parts.append("</div>")
    parts.append('<h2 class="sec">Cost and latency</h2><div class="grid">')
    for key in ("cost_distribution", "latency_distribution"):
        parts.append(f'<div class="card">{_chart_div(figs[key], "chart-" + key)}</div>')
    parts.append("</div>")
    if "run_trend" in figs:
        parts.append(f'<h2 class="sec">Run over run ({len(runs)} runs)</h2><div class="grid">')
        full = " full" if "run_cost_trend" not in figs else ""
        parts.append(f'<div class="card{full}">{_chart_div(figs["run_trend"], "chart-run_trend")}</div>')
        if "run_cost_trend" in figs:
            parts.append(f'<div class="card">{_chart_div(figs["run_cost_trend"], "chart-run_cost_trend")}</div>')
        parts.append("</div>")
    parts.append(f'<h2 class="sec">Review queue ({run.metrics["review_n"]} cases, threshold {run.threshold:g})</h2>')
    parts.append(review_section(run))
    parts.append(f'<h2 class="sec">Mismatches ({len(mismatches(run))} cases)</h2>')
    parts.append(mismatch_section(run))
    parts.append('<footer>Costs are list price estimates from the token counts Bedrock returns. '
                 'Labels come from the rule checker in labels.py. Synthetic data only.</footer>')
    parts.append(f"<script>{JS}</scr" + "ipt></div></body></html>")
    return "".join(parts)


# --------------------------------------------------------------------------- entry


PNG_NAMES = ["accuracy_by_decision", "confusion_matrix", "routing_mix", "cost_distribution",
             "latency_distribution", "confidence_histogram", "tool_calls_per_case",
             "tools_used_frequency", "run_trend", "run_cost_trend"]


def generate_dashboard(
    base: str,
    out_dir: Optional[str] = None,
    run_id: Optional[str] = None,
    png: bool = True,
) -> Dict[str, Any]:
    """Build dashboard.html and PNG charts. base is the run folder (for example out)."""
    from plotly.offline import get_plotlyjs

    runs = load_runs(base)
    run = pick_run(runs, run_id)
    out_dir = out_dir or os.path.join(base, "dashboard")
    os.makedirs(out_dir, exist_ok=True)

    figs = build_figures(runs, run)
    html_path = os.path.join(out_dir, "dashboard.html")
    with open(html_path, "w", encoding="utf-8") as f:
        f.write(render_html(runs, run, figs, get_plotlyjs()))

    pngs: List[str] = []
    png_failed: List[str] = []
    if png:
        png_dir = os.path.join(out_dir, "png")
        os.makedirs(png_dir, exist_ok=True)
        for key in PNG_NAMES:
            if key in figs:
                path = os.path.join(png_dir, f"{key}.png")
                if png_for(figs[key], path):
                    pngs.append(path)
                else:
                    png_failed.append(key)
    return {"html": html_path, "pngs": pngs, "png_failed": png_failed,
            "run_id": run.run_id, "runs": len(runs), "is_mock": run.is_mock}
