"""Plotly figures for the app. Points are clickable, so each chart can filter a table."""
from __future__ import annotations

from collections import Counter
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

import plotly.graph_objects as go

from dispute_triage import theme
from dispute_triage.dashboard import Run, confusion, rule_breakdown
from dispute_triage.evaluate import predicted

CONFIG = {"displayModeBar": False, "responsive": True}


def _layout(fig: go.Figure, height: int = 320) -> go.Figure:
    fig.update_layout(
        height=height, margin=dict(l=48, r=12, t=8, b=44), paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family=theme.FONT_STACK, size=12, color=theme.TEXT), hovermode="closest",
        legend=dict(orientation="h", yanchor="bottom", y=1.0, xanchor="right", x=1.0, bgcolor="rgba(0,0,0,0)"),
        hoverlabel=dict(font=dict(family=theme.FONT_STACK), bgcolor=theme.CARD, bordercolor=theme.LINE_STRONG),
        xaxis=dict(fixedrange=True), yaxis=dict(fixedrange=True))
    return fig


def _empty(text: str, height: int = 320) -> go.Figure:
    fig = go.Figure()
    fig.add_annotation(text=text, showarrow=False, font=dict(size=13, color=theme.MUTED), x=0.5, y=0.5,
                       xref="paper", yref="paper")
    fig.update_xaxes(visible=False)
    fig.update_yaxes(visible=False)
    return _layout(fig, height)


def blend(low: str, high: str, t: float) -> str:
    """A hex color t of the way from low to high."""
    t = max(0.0, min(1.0, t))
    a, b = theme.hex_to_rgb(low), theme.hex_to_rgb(high)
    return "#" + "".join(f"{round((x + (y - x) * t) * 255):02x}" for x, y in zip(a, b))


def decisions_figure(run: Run, decisions: Sequence[str]) -> go.Figure:
    """Model decisions per decision, next to the label counts when the run has labels."""
    if not run.rows:
        return _empty("No cases in this run")
    model = Counter(predicted(dict(r)) for r in run.rows)
    labels = Counter(str(r.get("label", "")).strip() for r in run.rows if str(r.get("label", "")).strip())
    fig = go.Figure()
    if labels:
        fig.add_bar(x=list(decisions), y=[labels[d] for d in decisions], name="Label", marker_color=theme.LINE_STRONG,
                    hovertemplate="%{x}<br>%{y} labeled<extra></extra>")
    fig.add_bar(x=list(decisions), y=[model[d] for d in decisions], name="Model",
                marker_color=[theme.decision_color(d) for d in decisions], text=[model[d] or "" for d in decisions],
                textposition="outside", cliponaxis=False, hovertemplate="%{x}<br>%{y} decided<extra></extra>")
    fig.update_layout(barmode="group", bargap=0.25)
    fig.update_traces(unselected=dict(marker=dict(opacity=0.35)))
    fig.update_xaxes(tickangle=-30, tickfont=dict(size=11), showgrid=False, automargin=True)
    fig.update_yaxes(title="cases", gridcolor=theme.LINE, zeroline=False, automargin=True)
    return _layout(fig)


def cell_matrix(rows: Sequence[str], cols: Sequence[str], counts: Mapping[Tuple[str, str], int],
                good: Callable[[str, str], bool], xtitle: str, ytitle: str, height: int = 340,
                bad_color: str = theme.DANGER) -> go.Figure:
    """A grid of squares you can click. Row and column names are the point's y and x."""
    if not rows or not cols:
        return _empty("No data to show")
    top = max([counts.get((r, c), 0) for r in rows for c in cols] or [1]) or 1
    xs, ys, colors, texts, text_colors, custom = [], [], [], [], [], []
    for r in rows:
        for c in cols:
            n = counts.get((r, c), 0)
            ok = good(r, c)
            if n == 0:
                color, tcolor = theme.SURFACE, theme.SUBTLE
            else:
                t = 0.25 + 0.75 * n / top
                color = blend(theme.ACCENT_SOFT if ok else theme.DANGER_SOFT, theme.ACCENT if ok else bad_color, t)
                tcolor = "#ffffff" if t > 0.55 else theme.INK
            xs.append(c), ys.append(r), colors.append(color), texts.append(str(n)), text_colors.append(tcolor)
            custom.append([r, c, n, "match" if ok else "differs"])
    size = max(26, min(46, int(230 / max(len(rows), len(cols)))))
    fig = go.Figure(go.Scatter(
        x=xs, y=ys, mode="markers+text", text=texts, textfont=dict(color=text_colors, size=13, family=theme.FONT_STACK),
        marker=dict(symbol="square", size=size, color=colors, line=dict(color=theme.LINE_STRONG, width=1)),
        customdata=custom, hovertemplate=ytitle + " %{customdata[0]}<br>" + xtitle + " %{customdata[1]}<br>"
        "%{customdata[2]} cases (%{customdata[3]})<extra></extra>", unselected=dict(marker=dict(opacity=0.4)),
        showlegend=False))
    fig.update_xaxes(title=dict(text=xtitle, standoff=10), type="category", categoryorder="array",
                     categoryarray=list(cols), tickangle=-30, tickfont=dict(size=11), showgrid=False, zeroline=False,
                     range=[-0.6, len(cols) - 0.4], side="bottom", automargin=True)
    fig.update_yaxes(title=dict(text=ytitle, standoff=8), type="category", categoryorder="array",
                     categoryarray=list(rows), autorange=False, tickfont=dict(size=11),
                     range=[len(rows) - 0.4, -0.6], showgrid=False, zeroline=False, automargin=True)
    return _layout(fig, height)


def confusion_figure(run: Run, decisions: Sequence[str]) -> go.Figure:
    labels, preds, z = confusion(run, decisions)
    if not labels or not preds:
        return _empty("No labeled rows in this run")
    counts = {(a, b): z[i][j] for i, a in enumerate(labels) for j, b in enumerate(preds)}
    return cell_matrix(labels, preds, counts, lambda r, c: r == c, "model decision", "label")


def rules_figure(run: Run) -> go.Figure:
    rows = rule_breakdown(run)
    if not rows:
        return _empty("No rule data in this run")
    ids = [r["rule"] for r in rows]
    fig = go.Figure()
    fig.add_bar(x=ids, y=[r["accepted"] for r in rows], name="Accepted", marker_color=theme.SUCCESS,
                hovertemplate="%{x}<br>%{y} accepted<extra></extra>")
    fig.add_bar(x=ids, y=[r["to_review"] for r in rows], name="To a person", marker_color=theme.WARNING,
                hovertemplate="%{x}<br>%{y} to a person<extra></extra>")
    fig.update_layout(barmode="stack", bargap=0.3)
    fig.update_traces(unselected=dict(marker=dict(opacity=0.35)))
    fig.update_xaxes(showgrid=False, type="category", categoryorder="array", categoryarray=ids, automargin=True)
    fig.update_yaxes(title="cases", gridcolor=theme.LINE, zeroline=False, automargin=True)
    return _layout(fig)


def compare_figure(matrix: Mapping[Tuple[str, str], int], decisions: Sequence[str]) -> go.Figure:
    """A decisions in rows, B decisions in columns. The diagonal is cases where both runs agree."""
    used = [d for d in decisions if any(d in k for k in matrix)]
    return cell_matrix(used, used, matrix, lambda r, c: r == c, "run B decision", "run A decision",
                       bad_color=theme.WARNING)
