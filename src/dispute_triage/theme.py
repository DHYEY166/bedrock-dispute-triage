"""One palette and one font stack for the dashboard, the PNG charts and the Quick pack PDF.

The values are written out in docs/design.md. A test checks that the two stay in step.
"""
from __future__ import annotations

from typing import Dict, Tuple

# Text and surfaces (slate)
INK = "#0f172a"        # titles, table header, strong numbers
TEXT = "#1e293b"       # body text
MUTED = "#64748b"      # labels and captions
SUBTLE = "#94a3b8"     # axis lines, label series, disabled text
LINE = "#e2e8f0"       # borders and grid lines
LINE_STRONG = "#cbd5e1"
BG = "#f8fafc"         # page background
SURFACE = "#f1f5f9"    # table header, zebra rows, chips
CARD = "#ffffff"       # cards and chart background

# The one accent (deep blue)
ACCENT = "#1d4ed8"
ACCENT_DARK = "#1e3a8a"
ACCENT_SOFT = "#eff6ff"

# Status colors, each with a soft background for pills and banners
SUCCESS = "#15803d"
SUCCESS_SOFT = "#f0fdf4"
WARNING = "#b45309"
WARNING_SOFT = "#fffbeb"
DANGER = "#b91c1c"
DANGER_SOFT = "#fef2f2"

# One fixed color per decision, used by every chart and pill.
DECISION_COLORS: Dict[str, str] = {
    "auto_credit": SUCCESS,
    "request_info": ACCENT,
    "human_review": WARNING,
    "escalate_fraud": DANGER,
    "deny_with_reason": "#475569",
}
# For decisions that a different policy adds.
EXTRA_COLORS: Tuple[str, ...] = ("#0f766e", "#6d28d9", "#0e7490", "#a16207", "#be185d")

FONT_STACK = 'Inter, ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif'
MONO_STACK = 'ui-monospace, "SF Mono", SFMono-Regular, Menlo, Consolas, "Liberation Mono", monospace'

ALL_COLORS: Tuple[str, ...] = tuple(sorted({
    INK, TEXT, MUTED, SUBTLE, LINE, LINE_STRONG, BG, SURFACE, CARD,
    ACCENT, ACCENT_DARK, ACCENT_SOFT, SUCCESS, SUCCESS_SOFT, WARNING, WARNING_SOFT, DANGER, DANGER_SOFT,
    *DECISION_COLORS.values(), *EXTRA_COLORS,
}))


def decision_color(decision: str) -> str:
    """The fixed color of a known decision, or a stable color from the extra list for a new one."""
    if decision in DECISION_COLORS:
        return DECISION_COLORS[decision]
    return EXTRA_COLORS[sum(ord(c) for c in str(decision)) % len(EXTRA_COLORS)]


def decision_colors(decisions) -> Dict[str, str]:
    """A color for every decision in the list. Extra decisions get distinct extra colors when possible."""
    out: Dict[str, str] = {}
    extras = iter(EXTRA_COLORS)
    for d in decisions:
        if d in DECISION_COLORS:
            out[d] = DECISION_COLORS[d]
        else:
            out[d] = next(extras, decision_color(d))
    return out


def hex_to_rgb(color: str) -> Tuple[float, float, float]:
    """A hex color as three floats from 0 to 1, for matplotlib."""
    c = color.lstrip("#")
    return tuple(int(c[i:i + 2], 16) / 255 for i in (0, 2, 4))  # type: ignore[return-value]
