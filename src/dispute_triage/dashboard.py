"""Dashboard for one or more runs: one offline HTML file, plus PNG charts.

The HTML file holds everything it needs. The Plotly JavaScript is inlined, so it
opens with no internet connection. The PNG charts are for a Quick Space or a blog post.
The page itself is built in dashboard_html.py. The colors and fonts live in theme.py.
"""
from __future__ import annotations

import csv
import contextlib
import json
import os
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from dispute_triage import theme
from dispute_triage.evaluate import _truthy, checker_stats, percentile, predicted
from dispute_triage.export import DEFAULT_REVIEW_THRESHOLD
from dispute_triage.schema import DECISIONS

# Kept for older imports. The real colors are in theme.py.
PALETTE = [theme.ACCENT, theme.SUCCESS, theme.WARNING, theme.DANGER, "#475569", *theme.EXTRA_COLORS]
LABEL_COLOR = theme.SUBTLE
GRID = theme.LINE
TEXT = theme.INK


def _num(v: Any) -> Optional[float]:
    if v is None or str(v).strip() == "":
        return None
    try:
        return float(v)
    except ValueError:
        return None


def decision_colors(decisions: Sequence[str]) -> Dict[str, str]:
    return theme.decision_colors(decisions)


# --------------------------------------------------------------------------- runs


def _parse_time(text: str) -> Optional[datetime]:
    text = (text or "").strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        pass
    m = re.match(r"^(\d{8}T\d{6})Z", text)  # a run id such as 20261211T050333Z-0034
    if m:
        try:
            return datetime.strptime(m.group(1), "%Y%m%dT%H%M%S")
        except ValueError:
            return None
    return None


@dataclass
class Run:
    run_id: str
    timestamp: str
    rows: List[Dict[str, str]]
    threshold: float = DEFAULT_REVIEW_THRESHOLD
    metrics: Dict[str, Any] = field(default_factory=dict)
    path: str = ""  # folder of this run, for example .../results/run_id=...
    summary: Dict[str, Any] = field(default_factory=dict)  # run_summary.json, when there is one

    @property
    def is_mock(self) -> bool:
        return any(str(r.get("backend", "")).lower() == "mock" for r in self.rows)

    @property
    def backend(self) -> str:
        return ", ".join(sorted({str(r.get("backend", "")) for r in self.rows if r.get("backend")})) or "unknown"

    @property
    def model(self) -> str:
        return ", ".join(sorted({str(r.get("model_id", "")) for r in self.rows if r.get("model_id")})) or "unknown"

    @property
    def region(self) -> str:
        """The Bedrock Region, when the run recorded it. Never guessed."""
        return str(self.summary.get("region") or "").strip()

    @property
    def mode(self) -> str:
        """Tools on, No tools, or Not recorded."""
        modes = {str(r.get("tools_mode", "")).strip() for r in self.rows} - {""}
        if "agent" in modes:
            return "Tools on"
        if modes:
            return "No tools"
        return "Not recorded"

    @property
    def when(self) -> str:
        """The run time as for example Dec 11, 2026 05:03 UTC."""
        t = _parse_time(self.timestamp) or _parse_time(str(self.summary.get("run_timestamp", ""))) \
            or _parse_time(self.run_id)
        if t is None:
            return self.timestamp or "Not recorded"
        return f"{t:%b} {t.day}, {t:%Y %H:%M} UTC"


def _read_csv(path: str) -> List[Dict[str, str]]:
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def load_runs(base: str, region: Optional[str] = None) -> List[Run]:
    """Load every run under a run folder. Accepts the folder itself or its `export` subfolder.

    region fills in the Region for runs whose summary did not record one.
    """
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
        summary: Dict[str, Any] = {}
        summary_path = os.path.join(root, "summaries", name, "run_summary.json")
        if os.path.exists(summary_path):
            try:
                with open(summary_path, encoding="utf-8") as f:
                    loaded = json.load(f)
                if isinstance(loaded, dict):
                    summary = loaded
                threshold = float(summary.get("review_threshold", threshold))
            except (ValueError, OSError):
                summary = {}
        if region and not str(summary.get("region") or "").strip():
            summary = dict(summary, region=region)
        ts = rows[0].get("run_timestamp", "") if rows else str(summary.get("run_timestamp", ""))
        runs.append(Run(run_id, ts, rows, threshold, path=os.path.join(results_dir, name), summary=summary))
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
        "n_valid": valid,
        "cost_total": sum(costs) if costs else None,
        "cost_per_case": sum(costs) / len(costs) if costs else None,
        "review_share": review / n if n else None,
        "review_n": review,
        "latency_p50": percentile(lats, 0.5),
        "latency_p95": percentile(lats, 0.95),
        "checker": checker_stats(rows),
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


# --------------------------------------------------------------------------- per-case helpers


def row_rule(row: Mapping[str, Any]) -> str:
    """The policy rule that decided the case: the checker's rule, else the clause the model cited."""
    return str(row.get("rule_id") or "").strip() or str(row.get("policy_clause") or "").strip()


def row_route(row: Mapping[str, Any]) -> str:
    """accept or human_review. Older runs have no route, so the review flag stands in. Blank if neither exists."""
    route = str(row.get("route") or "").strip()
    if route:
        return route
    if "needs_review" in row:
        return "human_review" if _needs_review(row) else "accept"
    return ""


def row_match(row: Mapping[str, Any]) -> str:
    """match, miss, or none (no label)."""
    label = str(row.get("label", "")).strip()
    if not label:
        return "none"
    return "match" if predicted(dict(row)) == label else "miss"


def _rule_key(rule: str) -> Tuple[str, int, str]:
    m = re.match(r"^([A-Za-z]*)(\d+)$", rule)
    return (m.group(1), int(m.group(2)), "") if m else ("~", 0, rule)


def rule_breakdown(run: Run) -> List[Dict[str, Any]]:
    """One entry per policy rule that decided at least one case, in rule order (P1, P2, ... P10)."""
    groups: Dict[str, List[Mapping[str, Any]]] = {}
    for r in run.rows:
        rule = row_rule(r)
        if rule:
            groups.setdefault(rule, []).append(r)
    out = []
    for rule in sorted(groups, key=_rule_key):
        rows = groups[rule]
        labeled = [r for r in rows if str(r.get("label", "")).strip()]
        outcomes = Counter(str(r.get("rule_decision", "")).strip() for r in rows if str(r.get("rule_decision", "")).strip())
        out.append({
            "rule": rule,
            "outcome": outcomes.most_common(1)[0][0] if outcomes else "",
            "cases": len(rows),
            "labeled": len(labeled),
            "correct": sum(1 for r in labeled if predicted(dict(r)) == r["label"]),
            "accepted": sum(1 for r in rows if row_route(r) == "accept"),
            "to_review": sum(1 for r in rows if row_route(r) == "human_review"),
        })
    return out


# --------------------------------------------------------------------------- charts

FONT_FAMILY = theme.FONT_STACK


def _no_data(fig: Any, text: str) -> None:
    """A blank panel with a message, and no axes to misread."""
    fig.add_annotation(text=text, showarrow=False, x=0.5, y=0.5, xref="paper", yref="paper",
                       font=dict(size=13, color=theme.MUTED))
    fig.update_xaxes(visible=False)
    fig.update_yaxes(visible=False)


def _base_layout(fig: Any, title: str, height: int = 360) -> Any:
    fig.update_layout(
        title=dict(text=title, font=dict(size=15, color=theme.INK), x=0.01, xanchor="left"),
        template="plotly_white",
        height=height,
        margin=dict(l=64, r=24, t=60, b=56),
        font=dict(family=FONT_FAMILY, size=12, color=theme.INK),
        paper_bgcolor=theme.CARD,
        plot_bgcolor=theme.CARD,
        hoverlabel=dict(bgcolor=theme.CARD, bordercolor=theme.LINE_STRONG, font=dict(family=FONT_FAMILY, size=12, color=theme.INK)),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1.0, font=dict(size=12, color=theme.TEXT)),
    )
    fig.update_xaxes(showgrid=False, zeroline=False, linecolor=theme.LINE_STRONG,
                     tickfont=dict(color=theme.MUTED), title_font=dict(color=theme.MUTED, size=12))
    fig.update_yaxes(gridcolor=theme.LINE, zeroline=False, linecolor=theme.LINE_STRONG,
                     tickfont=dict(color=theme.MUTED), title_font=dict(color=theme.MUTED, size=12))
    return fig


def _hist_marker(color: str) -> Dict[str, Any]:
    return dict(color=color, line=dict(color=theme.CARD, width=1))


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
            cliponaxis=False,
            marker_color=theme.ACCENT,
            hovertemplate="%{x}<br>accuracy %{y:.0%}<br>%{text}<extra></extra>",
        )
        fig.update_yaxes(range=[0, 1.18], tickformat=".0%", title="accuracy")
    else:
        _no_data(fig, "No labeled rows in this run")
    figs["accuracy_by_decision"] = _base_layout(fig, "Accuracy by label")

    # Confusion matrix: correct cells in the accent color, misses in the danger color
    labels, preds, z = confusion(run, decisions)
    fig = go.Figure()
    if labels and preds:
        hits = [[(v if (a == b and v) else None) for b, v in zip(preds, row)] for a, row in zip(labels, z)]
        misses = [[(v if (a != b and v) else None) for b, v in zip(preds, row)] for a, row in zip(labels, z)]
        top = max([v for row in z for v in row] or [1])
        for name, grid, low, high, tip in (
            ("correct", hits, theme.ACCENT_SOFT, theme.ACCENT, "correct"),
            ("miss", misses, theme.DANGER_SOFT, theme.DANGER, "miss"),
        ):
            fig.add_heatmap(
                z=grid, x=preds, y=labels, name=name, zmin=0, zmax=top,
                text=[["" if v is None else str(v) for v in row] for row in grid], texttemplate="%{text}",
                colorscale=[[0, low], [1, high]], showscale=False, xgap=3, ygap=3,
                hovertemplate="label %{y}<br>model %{x}<br>%{z} cases (" + tip + ")<extra></extra>",
            )
        fig.update_yaxes(autorange="reversed", title="label", showgrid=False)
        fig.update_xaxes(title="model decision", side="bottom")
    else:
        _no_data(fig, "No labeled rows in this run")
    figs["confusion_matrix"] = _base_layout(fig, "Confusion matrix")

    # Routing mix
    pred_counts, lab_counts = routing_mix(run, decisions)
    fig = go.Figure()
    fig.add_bar(name="Model decision", x=decisions, y=pred_counts, marker_color=theme.ACCENT)
    if any(lab_counts):
        fig.add_bar(name="Label", x=decisions, y=lab_counts, marker_color=theme.SUBTLE)
    fig.update_layout(barmode="group", bargap=0.35, bargroupgap=0.08)
    fig.update_yaxes(title="cases", rangemode="tozero")
    figs["routing_mix"] = _base_layout(fig, "Routing mix: model decision vs label")

    # Cases by rule and route
    rules = rule_breakdown(run)
    fig = go.Figure()
    if rules:
        fig.add_bar(name="Accepted", x=[r["rule"] for r in rules], y=[r["accepted"] for r in rules],
                    marker_color=theme.ACCENT, hovertemplate="%{x}<br>%{y} accepted<extra></extra>")
        fig.add_bar(name="Sent to a person", x=[r["rule"] for r in rules], y=[r["to_review"] for r in rules],
                    marker_color=theme.WARNING, hovertemplate="%{x}<br>%{y} sent to a person<extra></extra>")
        fig.update_layout(barmode="stack", bargap=0.35)
        fig.update_yaxes(title="cases", rangemode="tozero")
        fig.update_xaxes(title="policy rule", type="category")
    else:
        _no_data(fig, "No rule data in this run")
    figs["rule_breakdown"] = _base_layout(fig, "Cases by rule and route")

    # Cost distribution
    costs = [c for c in (_num(r.get("cost_usd")) for r in run.rows) if c is not None]
    fig = go.Figure()
    if costs:
        fig.add_histogram(x=costs, marker=_hist_marker(theme.ACCENT), nbinsx=min(20, max(5, len(costs) // 2)))
        fig.update_xaxes(title="cost per case (USD)", tickprefix="$")
        fig.update_yaxes(title="cases")
    else:
        _no_data(fig, "No cost data in this run")
    figs["cost_distribution"] = _base_layout(fig, "Cost per case")

    # Latency distribution
    lats = [v for v in (_num(r.get("latency_ms")) for r in run.rows) if v is not None and v > 0]
    fig = go.Figure()
    if lats:
        fig.add_histogram(x=lats, marker=_hist_marker(theme.ACCENT), nbinsx=min(20, max(5, len(lats) // 2)))
        p50, p95 = percentile(lats, 0.5), percentile(lats, 0.95)
        for v, name, dash in ((p50, "p50", "dash"), (p95, "p95", "dot")):
            fig.add_vline(x=v, line=dict(color=theme.INK, dash=dash, width=1.5),
                          annotation_text=f"{name} {v:,.0f} ms", annotation_position="top",
                          annotation_font=dict(color=theme.INK, size=11))
        fig.update_xaxes(title="latency (ms)")
        fig.update_yaxes(title="cases")
    else:
        _no_data(fig, "No latency data in this run")
    figs["latency_distribution"] = _base_layout(fig, "Latency per case")

    # Confidence histogram with threshold
    conf = [c for c in (_num(r.get("confidence")) for r in run.rows) if c is not None]
    fig = go.Figure()
    if conf:
        fig.add_histogram(x=conf, marker=_hist_marker(theme.ACCENT), xbins=dict(start=0, end=1.0001, size=0.05))
        fig.add_vline(x=run.threshold, line=dict(color=theme.DANGER, dash="dash", width=2),
                      annotation_text=f"review threshold {run.threshold:g}", annotation_position="top left",
                      annotation_font=dict(color=theme.DANGER, size=11))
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
        fig.add_bar(x=ids, y=calls, marker_color=theme.ACCENT, name="tool calls",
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
        fig.add_bar(x=names, y=[freq[k] for k in names], marker_color=theme.ACCENT,
                    text=[str(freq[k]) for k in names], textposition="outside", cliponaxis=False,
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
            ("accuracy", "accuracy", theme.ACCENT),
            ("JSON validity", "valid_rate", theme.SUCCESS),
            ("share to review", "review_share", theme.WARNING),
        ]
        for name, key, color in series:
            fig.add_scatter(name=name, x=xs, y=[r.metrics.get(key) for r in runs], mode="lines+markers",
                            line=dict(color=color, width=2), marker=dict(size=7), customdata=[r.run_id for r in runs],
                            hovertemplate="%{customdata}<br>%{y:.0%}<extra>" + name + "</extra>")
        fig.update_yaxes(range=[0, 1.05], tickformat=".0%")
        fig.update_xaxes(title="run time (UTC)")
        figs["run_trend"] = _base_layout(fig, "Run over run")

        cost_runs = [r for r in runs if r.metrics.get("cost_total") is not None]
        if len(cost_runs) >= 2:
            fig = go.Figure()
            fig.add_bar(x=[r.timestamp or r.run_id for r in cost_runs],
                        y=[r.metrics["cost_total"] for r in cost_runs], marker_color=theme.ACCENT,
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
    mfig.patch.set_facecolor(theme.CARD)
    title = fig.layout.title.text or ""
    series = [theme.ACCENT, theme.SUBTLE, theme.WARNING, theme.SUCCESS]
    for i, trace in enumerate(fig.data):
        kind = trace.type
        color = trace.marker.color if kind in ("bar", "histogram") and isinstance(trace.marker.color, str) else series[i % 4]
        if kind == "bar":
            ax.bar([str(x) for x in trace.x], [float(v) for v in trace.y], label=trace.name or "", color=color)
        elif kind == "heatmap":
            if i == 0:
                ax.imshow([[0 if v is None else v for v in row] for row in trace.z], cmap="Blues", aspect="auto")
                ax.set_xticks(range(len(trace.x)), [str(x) for x in trace.x], rotation=20)
                ax.set_yticks(range(len(trace.y)), [str(y) for y in trace.y])
            for r, row in enumerate(trace.z):
                for c, v in enumerate(row):
                    if v is not None:
                        ax.text(c, r, str(v), ha="center", va="center")
        elif kind == "histogram":
            ax.hist([float(v) for v in trace.x], bins=10, color=color)
        elif kind == "scatter":
            ax.plot(list(trace.x), list(trace.y), marker="o", label=trace.name or "", color=series[i % 4])
    if any(t.name for t in fig.data if t.type != "heatmap"):
        ax.legend(frameon=False)
    ax.set_title(title, loc="left", color=theme.INK)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    mfig.tight_layout()
    mfig.savefig(path)
    plt.close(mfig)


# --------------------------------------------------------------------------- html


def render_html(runs: Sequence[Run], run: Run, figs: Mapping[str, Any], plotly_js: str) -> str:
    from dispute_triage.dashboard_html import render_page

    return render_page(runs, run, figs, plotly_js)


# --------------------------------------------------------------------------- entry


PNG_NAMES = ["accuracy_by_decision", "confusion_matrix", "routing_mix", "cost_distribution",
             "latency_distribution", "confidence_histogram", "tool_calls_per_case",
             "tools_used_frequency", "run_trend", "run_cost_trend"]


def generate_dashboard(
    base: str,
    out_dir: Optional[str] = None,
    run_id: Optional[str] = None,
    png: bool = True,
    region: Optional[str] = None,
) -> Dict[str, Any]:
    """Build dashboard.html and PNG charts. base is the run folder (for example out)."""
    from plotly.offline import get_plotlyjs

    runs = load_runs(base, region=region)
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
