"""The dashboard page: one self-contained HTML file in the look described in docs/design.md.

Everything is plain HTML, CSS and a little JavaScript. The Plotly charts come inline, so the file works offline.
"""
from __future__ import annotations

import html as _html
import json
from typing import Any, Dict, List, Mapping, Optional, Sequence

from dispute_triage import theme
from dispute_triage.dashboard import (
    Run,
    all_decisions,
    mismatches,
    review_queue,
    row_match,
    row_route,
    row_rule,
    rule_breakdown,
    _num,
)


def _esc(v: Any) -> str:
    return _html.escape("" if v is None else str(v), quote=True)


def _pct(v: Optional[float]) -> str:
    return "n/a" if v is None else f"{v:.0%}"


def _usd(v: Optional[float], digits: int = 4) -> str:
    return "n/a" if v is None else "$" + f"{v:.{digits}f}"


def _ms(v: Optional[float]) -> str:
    if v is None:
        return "n/a"
    return f"{v:,.1f} ms" if v < 10 else f"{v:,.0f} ms"


def _rgba(color: str, alpha: float) -> str:
    r, g, b = (round(c * 255) for c in theme.hex_to_rgb(color))
    return f"rgba({r},{g},{b},{alpha})"


# --------------------------------------------------------------------------- style

CSS_TEMPLATE = r"""
:root{--ink:__INK__;--text:__TEXT__;--muted:__MUTED__;--subtle:__SUBTLE__;--line:__LINE__;--line-strong:__LINE_STRONG__;
--bg:__BG__;--surface:__SURFACE__;--card:__CARD__;--accent:__ACCENT__;--accent-dark:__ACCENT_DARK__;--accent-soft:__ACCENT_SOFT__;
--success:__SUCCESS__;--success-soft:__SUCCESS_SOFT__;--warning:__WARNING__;--warning-soft:__WARNING_SOFT__;
--danger:__DANGER__;--danger-soft:__DANGER_SOFT__;--font:__FONT__;--mono:__MONO__}
*{box-sizing:border-box}
html{scroll-behavior:smooth}
body{margin:0;background:var(--bg);color:var(--text);font-family:var(--font);font-size:14px;line-height:1.5;-webkit-font-smoothing:antialiased}
.wrap{max-width:1240px;margin:0 auto;padding:0 24px}
.appbar{position:sticky;top:0;z-index:20;background:var(--card);border-bottom:1px solid var(--line)}
.appbar .wrap{display:flex;align-items:center;justify-content:space-between;gap:16px;height:52px}
.brand{display:flex;align-items:center;gap:10px;font-weight:650;color:var(--ink);white-space:nowrap}
.brand .mark{width:10px;height:10px;border-radius:2px;background:var(--accent)}
.nav{display:flex;gap:2px;overflow-x:auto}
.nav a{color:var(--muted);text-decoration:none;padding:6px 10px;border-radius:6px;font-weight:500;white-space:nowrap}
.nav a:hover{background:var(--surface);color:var(--ink)}
.runhead{padding:28px 0 8px}
h1{font-size:24px;line-height:1.25;margin:0;color:var(--ink);font-weight:650;letter-spacing:-.01em}
.tagline{color:var(--muted);margin:4px 0 0}
.meta{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:0;margin:20px 0 0;background:var(--card);border:1px solid var(--line);border-radius:10px;overflow:hidden}
.meta div{padding:12px 16px;border-right:1px solid var(--line);min-width:0}
.meta div:last-child{border-right:0}
.meta dt{font-size:11px;text-transform:uppercase;letter-spacing:.06em;color:var(--muted);font-weight:600;margin:0}
.meta dd{margin:3px 0 0;color:var(--ink);font-weight:550;overflow-wrap:anywhere}
.meta dd.mono{font-family:var(--mono);font-size:12.5px}
.banner{padding:12px 16px;border-radius:8px;margin:16px 0 0;font-weight:550;background:var(--warning-soft);border:1px solid __WARNING_LINE__;color:var(--warning)}
section{padding-top:36px;scroll-margin-top:56px}
.sec-h{display:flex;align-items:baseline;justify-content:space-between;gap:12px;margin:0 0 12px;flex-wrap:wrap}
h2{font-size:17px;margin:0;color:var(--ink);font-weight:650}
h3{font-size:14px;margin:0;color:var(--ink);font-weight:600}
.sec-note{color:var(--muted);font-size:13px;margin:0}
.sub-h{margin:22px 0 10px;font-size:12px;text-transform:uppercase;letter-spacing:.06em;color:var(--muted);font-weight:600}
.kpis{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px}
.kpi{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px 16px;box-shadow:0 1px 2px rgba(15,23,42,.04)}
.kpi-l{color:var(--muted);font-size:11.5px;text-transform:uppercase;letter-spacing:.06em;font-weight:600}
.kpi-v{font-size:26px;line-height:1.2;font-weight:650;color:var(--ink);margin-top:6px;font-variant-numeric:tabular-nums;letter-spacing:-.01em}
.kpi-v.small{font-size:20px;padding-top:4px}
.kpi-s{color:var(--muted);font-size:12.5px;margin-top:4px}
.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px 14px 6px;overflow:hidden;box-shadow:0 1px 2px rgba(15,23,42,.04)}
.card.full{grid-column:1/-1}
.card-h{padding:0 4px 4px}
.card-h p{margin:2px 0 0;color:var(--muted);font-size:12.5px}
.panel{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:16px;box-shadow:0 1px 2px rgba(15,23,42,.04)}
.panel p{margin:0 0 12px;color:var(--text)}
.stats{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px;margin:16px 0 14px}
.stat{border:1px solid var(--line);border-radius:8px;padding:10px 12px;background:var(--bg)}
.stat-l{font-size:12px;color:var(--muted)}
.stat-v{font-size:20px;font-weight:650;color:var(--ink);font-variant-numeric:tabular-nums}
.stat-v.good{color:var(--success)}.stat-v.warn{color:var(--warning)}.stat-v.bad{color:var(--danger)}
.flow{display:flex;height:10px;border-radius:999px;overflow:hidden;background:var(--surface);margin:6px 0 8px}
.flow span{display:block;height:100%}
.legend{display:flex;gap:16px;flex-wrap:wrap;color:var(--muted);font-size:12.5px}
.legend i{display:inline-block;width:9px;height:9px;border-radius:2px;margin-right:6px;vertical-align:baseline}
.toolbar{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin:0 0 10px}
.toolbar input,.toolbar select,.toolbar button{height:34px;padding:0 10px;border:1px solid var(--line-strong);border-radius:6px;font:inherit;color:var(--text);background:var(--card)}
.toolbar input{flex:1 1 180px;min-width:160px}
.toolbar button{cursor:pointer;font-weight:500}
.toolbar button:hover{background:var(--surface)}
.toolbar input:focus,.toolbar select:focus,.toolbar button:focus-visible{outline:2px solid var(--accent);outline-offset:1px}
.tabs{display:inline-flex;border:1px solid var(--line-strong);border-radius:8px;overflow:hidden;background:var(--card)}
.toolbar .tabs button{border:0;border-right:1px solid var(--line);border-radius:0;height:32px;padding:0 14px;background:var(--card);color:var(--muted);font:inherit;font-weight:500;cursor:pointer}
.toolbar .tabs button:last-child{border-right:0}
.toolbar .tabs button.on{background:var(--accent);color:#fff}
.chips{display:flex;gap:6px;flex-wrap:wrap;align-items:center;margin:0 0 10px}
.chips-l{color:var(--muted);font-size:11.5px;text-transform:uppercase;letter-spacing:.06em;font-weight:600;margin-right:4px}
.chip{border:1px solid var(--line-strong);background:var(--card);border-radius:999px;padding:3px 11px;font-family:var(--mono);font-size:12px;cursor:pointer;color:var(--text)}
.chip:hover{background:var(--surface)}
.chip:focus-visible{outline:2px solid var(--accent);outline-offset:1px}
.chip .n{margin-left:7px;color:var(--muted);font-family:var(--font)}
.chip.on{background:var(--accent);border-color:var(--accent);color:#fff}
.chip.on .n{color:#fff}
.active{display:flex;gap:6px;flex-wrap:wrap;margin:0 0 8px}
.active:empty{display:none}
.afc{display:inline-flex;align-items:center;gap:2px;background:var(--accent-soft);color:var(--accent);border:1px solid var(--accent);border-radius:999px;padding:1px 3px 1px 10px;font-size:12px;font-weight:600}
.afc button{border:0;background:transparent;color:inherit;cursor:pointer;font-size:15px;line-height:1;padding:0 6px}
#chart-confusion_matrix .nsewdrag{cursor:pointer}
.count{color:var(--muted);font-size:13px;margin:0 0 8px 2px}
.tablebox{overflow:auto;max-height:640px;border:1px solid var(--line);border-radius:10px;background:var(--card);box-shadow:0 1px 2px rgba(15,23,42,.04)}
table{border-collapse:collapse;width:100%;font-size:13px}
th,td{padding:9px 12px;border-bottom:1px solid var(--line);text-align:left;vertical-align:middle}
th{position:sticky;top:0;z-index:2;background:var(--surface);color:var(--muted);font-size:11.5px;text-transform:uppercase;letter-spacing:.05em;font-weight:600;white-space:nowrap;user-select:none;border-bottom:1px solid var(--line-strong)}
th[data-sort]{cursor:pointer}
th[data-sort]:hover{color:var(--ink)}
th.sorted-asc::after{content:" \25B2";font-size:9px}
th.sorted-desc::after{content:" \25BC";font-size:9px}
td.num,th.num{text-align:right;font-variant-numeric:tabular-nums}
td.mono{font-family:var(--mono);font-size:12.5px;color:var(--ink)}
tbody.case tr.main{cursor:pointer}
tbody.case tr.main:hover td{background:var(--bg)}
tbody.case tr.main:focus-visible{outline:2px solid var(--accent);outline-offset:-2px}
tbody.case.open tr.main td{background:var(--accent-soft)}
td.chev{width:28px;padding-right:0;color:var(--subtle)}
td.chev::before{content:"\25B8";display:inline-block;transition:transform .12s}
tbody.case.open td.chev::before{transform:rotate(90deg);color:var(--accent)}
tbody.case:last-child td{border-bottom:0}
tr.detail td{background:var(--bg);padding:16px 18px 18px;border-bottom:1px solid var(--line)}
.detail-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:18px}
.detail h4{margin:0 0 6px;font-size:11px;text-transform:uppercase;letter-spacing:.06em;color:var(--muted);font-weight:600}
.detail-grid>div>h4:not(:first-child){margin-top:14px}
.detail p{margin:0 0 6px;overflow-wrap:anywhere}
.detail ul{margin:0;padding:0;list-style:none}
.detail li{font-family:var(--mono);font-size:12px;color:var(--ink);padding:2px 0;overflow-wrap:anywhere}
.detail .k{color:var(--muted)}
.detail .quote{color:var(--muted);font-style:italic}
.detail .err{color:var(--danger);font-weight:550}
.pill{display:inline-block;padding:1px 9px;border-radius:999px;font-size:12px;font-weight:600;line-height:1.6;white-space:nowrap}
.pill.ok{background:var(--success-soft);color:var(--success)}
.pill.warn{background:var(--warning-soft);color:var(--warning)}
.pill.bad{background:var(--danger-soft);color:var(--danger)}
.pill.neutral{background:var(--surface);color:var(--muted)}
.bar{display:inline-block;width:64px;height:6px;border-radius:999px;background:var(--surface);vertical-align:middle;margin-right:8px;overflow:hidden}
.bar b{display:block;height:100%;background:var(--accent)}
tr.rule-row{cursor:pointer}
tr.rule-row:hover td{background:var(--bg)}
.desc{color:var(--muted);max-width:460px}
.empty{padding:22px;color:var(--muted);text-align:center}
.note{color:var(--muted);font-size:12.5px;margin:8px 2px 0}
footer{color:var(--muted);font-size:12px;margin:40px 0 32px;padding-top:16px;border-top:1px solid var(--line)}
@media (max-width:1000px){.kpis{grid-template-columns:repeat(2,minmax(0,1fr))}.stats{grid-template-columns:repeat(2,minmax(0,1fr))}.detail-grid{grid-template-columns:1fr}}
@media (max-width:900px){.grid{grid-template-columns:1fr}}
@media (max-width:560px){.kpis{grid-template-columns:1fr}.wrap{padding:0 14px}.nav{display:none}}
@media print{.appbar{position:static}.tablebox{max-height:none}}
"""


def _css() -> str:
    mapping = {
        "__INK__": theme.INK, "__TEXT__": theme.TEXT, "__MUTED__": theme.MUTED, "__SUBTLE__": theme.SUBTLE,
        "__LINE_STRONG__": theme.LINE_STRONG, "__LINE__": theme.LINE, "__BG__": theme.BG,
        "__SURFACE__": theme.SURFACE, "__CARD__": theme.CARD, "__ACCENT_DARK__": theme.ACCENT_DARK,
        "__ACCENT_SOFT__": theme.ACCENT_SOFT, "__ACCENT__": theme.ACCENT, "__SUCCESS_SOFT__": theme.SUCCESS_SOFT,
        "__SUCCESS__": theme.SUCCESS, "__WARNING_SOFT__": theme.WARNING_SOFT, "__WARNING_LINE__": _rgba(theme.WARNING, 0.35),
        "__WARNING__": theme.WARNING, "__DANGER_SOFT__": theme.DANGER_SOFT, "__DANGER__": theme.DANGER,
        "__FONT__": theme.FONT_STACK, "__MONO__": theme.MONO_STACK,
    }
    css = CSS_TEMPLATE
    for key in sorted(mapping, key=len, reverse=True):
        css = css.replace(key, mapping[key])
    return css


JS = r"""
(function(){
  var table = document.getElementById('case-table');
  if (!table) return;
  var bodies = function(){ return Array.prototype.slice.call(table.querySelectorAll('tbody.case')); };
  var els = {
    q: document.getElementById('f-search'), decision: document.getElementById('f-decision'),
    route: document.getElementById('f-route'), rule: document.getElementById('f-rule'),
    match: document.getElementById('f-match'), count: document.getElementById('case-count'),
    none: document.getElementById('no-match')
  };
  var preset = 'all', labelF = '';
  var activeBox = document.getElementById('active-filters');
  function activeList(){
    var out = [];
    if (els.decision.value) out.push(['decision', 'Decision', els.decision.value]);
    if (labelF) out.push(['label', 'Label', labelF]);
    if (els.rule.value) out.push(['rule', 'Rule', els.rule.value]);
    if (els.route.value) out.push(['route', 'Route', els.route.value]);
    if (els.match.value) out.push(['match', 'Match', els.match.value]);
    if (els.q.value) out.push(['q', 'Search', els.q.value]);
    return out;
  }
  function drawActive(){
    if (!activeBox) return;
    while (activeBox.firstChild) activeBox.removeChild(activeBox.firstChild);
    activeList().forEach(function(item){
      var chip = document.createElement('span'); chip.className = 'afc';
      chip.appendChild(document.createTextNode(item[1] + ': ' + item[2]));
      var x = document.createElement('button'); x.type = 'button'; x.textContent = '\u00d7';
      x.setAttribute('aria-label', 'Remove filter ' + item[1]);
      x.addEventListener('click', function(){ clearOne(item[0]); });
      chip.appendChild(x); activeBox.appendChild(chip);
    });
  }
  function clearOne(k){
    if (k === 'label') labelF = '';
    else if (k === 'q') els.q.value = '';
    else els[k].value = '';
    apply();
  }
  function apply(){
    var q = (els.q.value || '').toLowerCase(), shown = 0;
    bodies().forEach(function(b){
      var ok = (!q || b.textContent.toLowerCase().indexOf(q) !== -1)
        && (!labelF || b.getAttribute('data-label') === labelF)
        && (!els.decision.value || b.getAttribute('data-decision') === els.decision.value)
        && (!els.route.value || b.getAttribute('data-route') === els.route.value)
        && (!els.rule.value || b.getAttribute('data-rule') === els.rule.value)
        && (!els.match.value || b.getAttribute('data-match') === els.match.value)
        && (preset !== 'review' || b.getAttribute('data-review') === '1')
        && (preset !== 'miss' || b.getAttribute('data-match') === 'miss');
      b.style.display = ok ? '' : 'none';
      if (ok) shown++;
    });
    els.count.textContent = shown + ' of ' + bodies().length + ' cases shown';
    Array.prototype.forEach.call(document.querySelectorAll('button.chip'), function(c){
      c.classList.toggle('on', c.getAttribute('data-rule') === els.rule.value);
    });
    drawActive();
    if (els.none) els.none.style.display = (shown === 0 && bodies().length > 0) ? '' : 'none';
  }
  function setPreset(p){
    preset = p;
    Array.prototype.forEach.call(document.querySelectorAll('[data-preset]'), function(btn){
      btn.classList.toggle('on', btn.getAttribute('data-preset') === p);
    });
    apply();
  }
  Array.prototype.forEach.call(document.querySelectorAll('[data-preset]'), function(btn){
    btn.addEventListener('click', function(){ setPreset(btn.getAttribute('data-preset')); });
  });
  ['q','decision','route','rule','match'].forEach(function(k){
    els[k].addEventListener(k === 'q' ? 'input' : 'change', apply);
  });
  var reset = document.getElementById('f-reset');
  if (reset) reset.addEventListener('click', function(){
    els.q.value = ''; els.decision.value = ''; els.route.value = ''; els.rule.value = ''; els.match.value = '';
    labelF = '';
    setPreset('all');
  });
  function toggle(b){
    var open = !b.classList.contains('open');
    b.classList.toggle('open', open);
    var d = b.querySelector('tr.detail'), m = b.querySelector('tr.main');
    if (d) d.hidden = !open;
    if (m) m.setAttribute('aria-expanded', open ? 'true' : 'false');
  }
  bodies().forEach(function(b){
    var m = b.querySelector('tr.main');
    m.addEventListener('click', function(){ toggle(b); });
    m.addEventListener('keydown', function(e){ if (e.key === 'Enter' || e.key === ' '){ e.preventDefault(); toggle(b); } });
  });
  var heads = table.querySelectorAll('thead th');
  Array.prototype.forEach.call(heads, function(th, i){
    var key = th.getAttribute('data-sort');
    if (!key) return;
    th.addEventListener('click', function(){
      var asc = !th.classList.contains('sorted-asc'), numeric = th.classList.contains('num');
      Array.prototype.forEach.call(heads, function(h){ h.classList.remove('sorted-asc','sorted-desc'); });
      th.classList.add(asc ? 'sorted-asc' : 'sorted-desc');
      function val(b){ var c = b.querySelector('tr.main').children[i]; var v = c ? c.getAttribute('data-v') : ''; return v === null ? '' : v; }
      var rows = bodies();
      rows.sort(function(a, b){
        var x = val(a), y = val(b), r;
        if (numeric){
          var nx = parseFloat(x), ny = parseFloat(y);
          if (isNaN(nx) && isNaN(ny)) r = 0; else if (isNaN(nx)) return 1; else if (isNaN(ny)) return -1; else r = nx - ny;
        } else r = x.localeCompare(y);
        return asc ? r : -r;
      });
      var anchor = document.getElementById('no-match-body');
      rows.forEach(function(b){ table.insertBefore(b, anchor); });
    });
  });
  Array.prototype.forEach.call(document.querySelectorAll('tr.rule-row'), function(tr){
    tr.addEventListener('click', function(){
      els.rule.value = tr.getAttribute('data-rule');
      setPreset('all');
      document.getElementById('cases').scrollIntoView();
    });
  });
  Array.prototype.forEach.call(document.querySelectorAll('button.chip'), function(c){
    c.addEventListener('click', function(){
      var rule = c.getAttribute('data-rule');
      els.rule.value = els.rule.value === rule ? '' : rule;
      apply();
    });
  });
  function onMatrixClick(ev){
    var p = ev && ev.points && ev.points[0];
    if (!p) return;
    els.decision.value = String(p.x);
    labelF = String(p.y);
    setPreset('all');
    var box = document.getElementById('cases');
    if (box && box.scrollIntoView) box.scrollIntoView();
  }
  function hookMatrix(){
    var gd = document.getElementById('chart-confusion_matrix');
    if (gd && typeof gd.on === 'function' && !gd._matrixHooked){ gd._matrixHooked = true; gd.on('plotly_click', onMatrixClick); }
  }
  hookMatrix();
  window.addEventListener('load', hookMatrix);
  setTimeout(hookMatrix, 800);
  apply();
})();
"""


# --------------------------------------------------------------------------- pieces


def _pill(text: str, kind: str = "neutral", color: Optional[str] = None) -> str:
    if color:
        style = f' style="background:{_rgba(color, 0.10)};color:{color}"'
        return f'<span class="pill"{style}>{_esc(text)}</span>'
    return f'<span class="pill {kind}">{_esc(text)}</span>'


def _decision_pill(decision: str) -> str:
    if not str(decision).strip():
        return '<span class="pill neutral">none</span>'
    return _pill(decision, color=theme.decision_color(decision))


def _kpi(label: str, value: str, sub: str, stat: str, small: bool = False) -> str:
    cls = "kpi-v small" if small else "kpi-v"
    return (f'<div class="kpi"><div class="kpi-l">{_esc(label)}</div>'
            f'<div class="{cls}" data-stat="{stat}">{_esc(value)}</div>'
            f'<div class="kpi-s">{_esc(sub)}</div></div>')


def kpi_cards(run: Run) -> str:
    m = run.metrics
    c = m.get("checker")
    if c:
        checker_value = _pct(c["agree_rate"])
        checker_sub = (f'{c["first_pass_disagreements"]} retried, {c["retries_resolved"]} fixed, '
                       f'{c["still_disagree"]} still disagree')
    else:
        checker_value, checker_sub = "n/a", "No checker data in this run"
    n_review = m["review_n"]
    review_sub = (f'{_pct(m["review_share"])} of cases, threshold {run.threshold:g}' if m["n"] else "No cases")
    cards = [
        _kpi("Accuracy", _pct(m["accuracy"]), f'{m["correct"]} of {m["n_labeled"]} labeled cases', "kpi-accuracy"),
        _kpi("Cases", str(m["n"]), f'{m["n_labeled"]} with a label', "kpi-cases"),
        _kpi("Total cost", _usd(m["cost_total"]), "at list price", "kpi-total-cost"),
        _kpi("Cost per case", _usd(m["cost_per_case"], 5), "at list price", "kpi-cost-per-case"),
        _kpi("Latency p50 / p95", f'{_ms(m["latency_p50"])} / {_ms(m["latency_p95"])}', "per case", "kpi-latency", small=True),
        _kpi("To review", str(n_review), review_sub, "kpi-review"),
        _kpi("Checker agreement", checker_value, checker_sub, "kpi-checker"),
        _kpi("JSON validity", _pct(m["valid_rate"]), "after at most one repair retry", "kpi-valid"),
    ]
    return '<div class="kpis">' + "".join(cards) + "</div>"


def _chart(fig: Any, key: str) -> str:
    import plotly.graph_objects as go

    f = go.Figure(fig)
    f.update_layout(title=None, margin=dict(l=56, r=20, t=44, b=48))
    return f.to_html(full_html=False, include_plotlyjs=False, div_id="chart-" + key,
                     config={"displaylogo": False, "responsive": True,
                             "modeBarButtonsToRemove": ["lasso2d", "select2d"]})


def _card_inner(figs: Mapping[str, Any], key: str, title: str, text: str) -> str:
    return f'<div class="card-h"><h3>{_esc(title)}</h3><p>{_esc(text)}</p></div>{_chart(figs[key], key)}'


def _card(figs: Mapping[str, Any], key: str, title: str, text: str, full: bool = False) -> str:
    cls = "card full" if full else "card"
    return f'<div class="{cls}">{_card_inner(figs, key, title, text)}</div>'


def _rule_descriptions() -> Dict[str, str]:
    try:
        from dispute_triage.policy_engine import load_rules

        rules = load_rules()
        table = getattr(rules, "rules", None)
        if isinstance(table, dict):
            return {str(k): str(getattr(v, "description", "")) for k, v in table.items()}
        return {str(r.id): str(r.description) for r in table or []}
    except Exception:
        return {}


def rules_section(run: Run) -> str:
    rows = rule_breakdown(run)
    if not rows:
        return '<div class="panel"><div class="empty">No rule data in this run.</div></div>'
    has_checker_rule = any(str(r.get("rule_id") or "").strip() for r in run.rows)
    desc = _rule_descriptions()
    body = []
    for r in rows:
        acc = (r["correct"] / r["labeled"]) if r["labeled"] else None
        bar = ""
        if acc is not None:
            bar = f'<span class="bar"><b style="width:{acc * 100:.0f}%"></b></span>'
        acc_text = f'{r["correct"]}/{r["labeled"]}' if r["labeled"] else "n/a"
        text = desc.get(r["rule"], "")
        short = text if len(text) <= 150 else text[:147].rstrip() + "..."
        outcome = _decision_pill(r["outcome"]) if r["outcome"] else "n/a"
        body.append(
            f'<tr class="rule-row" data-rule="{_esc(r["rule"])}" title="Show these cases">'
            f'<td class="mono">{_esc(r["rule"])}</td><td>{outcome}</td>'
            f'<td class="num">{r["cases"]}</td><td>{bar}{acc_text}</td>'
            f'<td class="num">{r["accepted"]}</td><td class="num">{r["to_review"]}</td>'
            f'<td class="desc">{_esc(short)}</td></tr>')
    note = ""
    if not has_checker_rule:
        note = ('<p class="note">No rule data from the checker in this run. The table uses the clause '
                'the model cited instead.</p>')
    head = ('<th>Rule</th><th>Rule outcome</th><th class="num">Cases</th><th>Correct</th>'
            '<th class="num">Accepted</th><th class="num">To a person</th><th>Policy text</th>')
    return (f'<div class="tablebox"><table id="rule-table"><thead><tr>{head}</tr></thead>'
            f'<tbody>{"".join(body)}</tbody></table></div>{note}'
            '<p class="note">Select a rule to see its cases in the table below.</p>')


def checker_section(run: Run) -> str:
    c = run.metrics.get("checker")
    if not c:
        return ('<div class="panel"><div class="empty">No checker data in this run. Older runs, and runs made with '
                '--no-checker, do not have it.</div></div>')

    def tile(label: str, value: Any, name: str, tone: str = "") -> str:
        cls = "stat-v" + (" " + tone if tone else "")
        return (f'<div class="stat"><div class="stat-l">{_esc(label)}</div>'
                f'<div class="{cls}" data-stat="{name}">{_esc(value)}</div></div>')

    labeled = bool(c["labeled"])
    na = "n/a"
    tiles = [
        tile("Agreement with the rules", _pct(c["agree_rate"]), "checker-agree-rate"),
        tile("Disagreed on the first pass", c["first_pass_disagreements"], "checker-first-pass"),
        tile("Fixed by the one retry", c["retries_resolved"], "checker-resolved", "good" if c["retries_resolved"] else ""),
        tile("Still disagree, sent to a person", c["still_disagree"], "checker-still", "warn" if c["still_disagree"] else ""),
        tile("Wrong decisions caught", c["caught_errors"] if labeled else na, "checker-caught", "good" if labeled and c["caught_errors"] else ""),
        tile("False alarms", c["false_alarms"] if labeled else na, "checker-false-alarms"),
        tile("Wrong decisions missed", c["missed_errors"] if labeled else na, "checker-missed", "bad" if labeled and c["missed_errors"] else ""),
        tile("Rows with a quote problem", c["quote_problems"], "checker-quotes"),
    ]
    agreed_first = max(c["agreed"] - c["retries_resolved"], 0)
    parts = [
        (agreed_first, theme.ACCENT, "Agreed on the first pass"),
        (c["retries_resolved"], theme.SUCCESS, "Agreed after the retry"),
        (c["still_disagree"], theme.WARNING, "Still disagreed, sent to a person"),
        (c["errors"], theme.DANGER, "Checker could not run, sent to a person"),
    ]
    total = max(c["rows"], 1)
    flow = "".join(f'<span style="width:{n / total * 100:.2f}%;background:{col}" title="{_esc(name)}: {n}"></span>'
                   for n, col, name in parts if n)
    legend = "".join(f'<span><i style="background:{col}"></i>{_esc(name)} ({n})</span>' for n, col, name in parts)
    routes = ", ".join(f"{_esc(k or 'none')} {v}" for k, v in sorted(c["routes"].items()))
    return (
        '<div class="panel">'
        "<p>After the model decides, plain code applies the written rules in data/policy_rules.yaml. "
        "If the rules disagree with the model, the model gets one retry. If it still disagrees, "
        "the case goes to a person.</p>"
        f'<div class="flow">{flow}</div><div class="legend">{legend}</div>'
        f'<div class="stats">{"".join(tiles)}</div>'
        f'<p class="note">Routes: {routes}. The checker only knows the written rules. Labels in this demo come '
        "from the same rules, so a high agreement here is expected.</p></div>"
    )


def _facts_html(raw: str) -> str:
    raw = str(raw or "").strip()
    if not raw:
        return '<p class="k">Not recorded</p>'
    try:
        data = json.loads(raw)
    except ValueError:
        return f"<p>{_esc(raw)}</p>"
    if not isinstance(data, dict) or not data:
        return f"<p>{_esc(raw)}</p>"
    items = []
    for name, f in data.items():
        if isinstance(f, dict):
            quote = f.get("quote")
            extra = f' <span class="quote">"{_esc(quote)}"</span>' if quote else ""
            items.append(f'<li><span class="k">{_esc(name)}</span> = {_esc(f.get("value"))}{extra}</li>')
        else:
            items.append(f'<li><span class="k">{_esc(name)}</span> = {_esc(f)}</li>')
    return "<ul>" + "".join(items) + "</ul>"


def _evidence_html(raw: str) -> str:
    parts = [p.strip() for p in str(raw or "").split(" | ") if p.strip()]
    if not parts:
        return '<p class="k">Not recorded</p>'
    return "<ul>" + "".join(f"<li>{_esc(p)}</li>" for p in parts) + "</ul>"


def _text_or_missing(v: Any) -> str:
    s = str(v or "").strip()
    return f"<p>{_esc(s)}</p>" if s else '<p class="k">Not recorded</p>'


def _yes_no(v: str) -> str:
    return "yes" if v.lower() in ("1", "true", "yes") else "no"


def _detail(r: Mapping[str, Any]) -> str:
    err = str(r.get("error", "") or "").strip()
    errblock = f'<h4>Error</h4><p class="err">{_esc(err)}</p>' if err else ""
    checker_bits = []
    for label, key in (("Rule", "rule_id"), ("Rule outcome", "rule_decision"), ("Agrees", "checker_agrees"),
                       ("Retried", "checker_retry"), ("Route", "route"), ("Quote problems", "quote_problems")):
        v = str(r.get(key, "") or "").strip()
        if key in ("checker_agrees", "checker_retry") and v:
            v = _yes_no(v)
        checker_bits.append(f'<li><span class="k">{label}</span> = {_esc(v) if v else "n/a"}</li>')
    stats = []
    for label, key in (("Attempts", "attempts"), ("Input tokens", "input_tokens"), ("Output tokens", "output_tokens"),
                       ("Tool calls", "tool_calls"), ("Tools used", "tools_used")):
        v = str(r.get(key, "") or "").strip()
        if v:
            stats.append(f'<li><span class="k">{label}</span> = {_esc(v)}</li>')
    missing = str(r.get("missing_info", "") or "").strip()
    clause = str(r.get("policy_clause", "") or "").strip()
    reason_col = (
        "<div><h4>Model reason</h4>"
        + _text_or_missing(r.get("reason"))
        + f'<p><span class="k">Clause cited:</span> {_esc(clause) if clause else "n/a"}</p>'
        + (f'<p><span class="k">Missing info:</span> {_esc(missing)}</p>' if missing else "")
        + errblock
        + f'<h4>Checker</h4><ul>{"".join(checker_bits)}</ul>'
        + (f'<h4>Run</h4><ul>{"".join(stats)}</ul>' if stats else "")
        + "</div>"
    )
    return (
        '<div class="detail-grid">'
        "<div><h4>Customer</h4>"
        f'<p><span class="k">Reason:</span> {_esc(r.get("customer_reason", "") or "n/a")}</p>'
        f'{_text_or_missing(r.get("customer_narrative"))}'
        "<h4>Merchant evidence</h4>"
        f'{_text_or_missing(r.get("merchant_evidence"))}</div>'
        "<div><h4>Evidence from lookups</h4>"
        f'{_evidence_html(r.get("evidence", ""))}'
        "<h4>Extracted facts</h4>"
        f'{_facts_html(r.get("extracted_facts", ""))}</div>'
        + reason_col + "</div>"
    )


def _fmt_amount(v: Any) -> str:
    n = _num(v)
    return "n/a" if n is None else "$" + f"{n:,.2f}"


def _case_body(r: Mapping[str, Any]) -> str:
    decision = str(r.get("decision", "")).strip()
    label = str(r.get("label", "")).strip()
    rule = row_rule(r)
    route = row_route(r)
    match = row_match(r)
    review = "1" if str(r.get("needs_review", "")).strip().lower() in ("1", "true", "yes") else "0"
    conf, cost, lat = _num(r.get("confidence")), _num(r.get("cost_usd")), _num(r.get("latency_ms"))
    valid = str(r.get("valid_json", "true")).strip().lower() in ("1", "true", "yes", "")
    match_cell = {"match": _pill("Match", "ok"), "miss": _pill("Miss", "bad"),
                  "none": _pill("No label", "neutral")}[match]
    decision_cell = _decision_pill(decision) if valid else _pill("Invalid output", "bad")
    if route == "accept":
        route_cell = _pill("Accept", "ok")
    elif route == "human_review":
        route_cell = _pill("Human review", "warn")
    else:
        route_cell = '<span class="pill neutral">n/a</span>'
    cid = str(r.get("dispute_id", ""))
    attrs = (f'data-id="{_esc(cid)}" data-decision="{_esc(decision)}" data-label="{_esc(label)}" '
             f'data-rule="{_esc(rule)}" data-route="{_esc(route)}" data-match="{match}" data-review="{review}"')
    amount = r.get("amount_usd", "")
    conf_v = "" if conf is None else conf
    cost_v = "" if cost is None else cost
    lat_v = "" if lat is None else lat
    conf_t = "n/a" if conf is None else f"{conf:.2f}"
    return (
        f'<tbody class="case" {attrs}>'
        '<tr class="main" tabindex="0" aria-expanded="false">'
        '<td class="chev"></td>'
        f'<td class="mono" data-v="{_esc(cid)}">{_esc(cid)}</td>'
        f'<td class="num" data-v="{_esc(amount)}">{_fmt_amount(amount)}</td>'
        f'<td data-v="{_esc(label)}">{_decision_pill(label) if label else _pill("none")}</td>'
        f'<td data-v="{_esc(decision)}">{decision_cell}</td>'
        f'<td data-v="{match}">{match_cell}</td>'
        f'<td class="mono" data-v="{_esc(rule)}">{_esc(rule) if rule else "n/a"}</td>'
        f'<td data-v="{_esc(route)}">{route_cell}</td>'
        f'<td class="num" data-v="{conf_v}">{conf_t}</td>'
        f'<td class="num" data-v="{cost_v}">{_usd(cost, 4)}</td>'
        f'<td class="num" data-v="{lat_v}">{_ms(lat)}</td>'
        "</tr>"
        f'<tr class="detail" hidden><td colspan="11">{_detail(r)}</td></tr>'
        "</tbody>"
    )


def _options(values: Sequence[str], first: str) -> str:
    return f'<option value="">{_esc(first)}</option>' + "".join(
        f'<option value="{_esc(v)}">{_esc(v)}</option>' for v in values)


def cases_section(run: Run) -> str:
    rows = run.rows
    if not rows:
        return '<div class="panel"><div class="empty">No cases in this run.</div></div>'
    decisions = all_decisions([run])
    routes = sorted({row_route(r) for r in rows} - {""})
    rules = sorted({row_rule(r) for r in rows} - {""}, key=lambda x: (len(x), x))
    chips = ""
    breakdown = rule_breakdown(run)
    if breakdown:
        chips = ('<div class="chips" id="rule-chips"><span class="chips-l">Rules</span>' + "".join(
            f'<button type="button" class="chip" data-rule="{_esc(b["rule"])}" title="Show the cases decided by {_esc(b["rule"])}">'
            f'{_esc(b["rule"])}<span class="n">{b["cases"]}</span></button>' for b in breakdown) + "</div>")
    toolbar = (
        chips
        + '<div class="toolbar">'
        f'<div class="tabs"><button type="button" class="on" data-preset="all">All ({len(rows)})</button>'
        f'<button type="button" data-preset="review">Review queue ({len(review_queue(run))})</button>'
        f'<button type="button" data-preset="miss">Mismatches ({len(mismatches(run))})</button></div>'
        '<input type="search" id="f-search" placeholder="Search cases, merchants, reasons" aria-label="Search cases">'
        f'<select id="f-decision" aria-label="Decision">{_options(decisions, "All decisions")}</select>'
        f'<select id="f-route" aria-label="Route">{_options(routes, "All routes")}</select>'
        f'<select id="f-rule" aria-label="Rule">{_options(rules, "All rules")}</select>'
        '<select id="f-match" aria-label="Match"><option value="">Match and miss</option>'
        '<option value="match">Match</option><option value="miss">Miss</option>'
        '<option value="none">No label</option></select>'
        '<button type="button" id="f-reset">Reset</button></div>'
        '<div class="active" id="active-filters" aria-live="polite"></div>'
        '<div class="count" id="case-count"></div>'
    )
    cols = [("", None, ""), ("Case", "id", ""), ("Amount", "amount", "num"), ("Label", "label", ""),
            ("Decision", "decision", ""), ("Match", "match", ""), ("Rule", "rule", ""), ("Route", "route", ""),
            ("Confidence", "confidence", "num"), ("Cost", "cost", "num"), ("Latency", "latency", "num")]
    head = "".join(
        (f'<th data-sort="{k}"' if k else "<th") + (f' class="{c}"' if c else "") + f">{_esc(t)}</th>"
        for t, k, c in cols)
    body = "".join(_case_body(r) for r in rows)
    return (
        toolbar
        + f'<div class="tablebox"><table id="case-table"><thead><tr>{head}</tr></thead>{body}'
        '<tbody id="no-match-body"><tr id="no-match" style="display:none"><td colspan="11" class="empty">'
        "No cases match these filters.</td></tr></tbody></table></div>"
        '<p class="note">Select a row to see the evidence, the extracted facts, the model reason and the checker result. '
        "Select a column header to sort.</p>"
    )


def render_page(runs: Sequence[Run], run: Run, figs: Mapping[str, Any], plotly_js: str) -> str:
    p: List[str] = []
    p.append('<!doctype html><html lang="en"><head><meta charset="utf-8">')
    p.append('<meta name="viewport" content="width=device-width, initial-scale=1">')
    p.append(f"<title>Dispute triage dashboard: {_esc(run.run_id)}</title>")
    p.append(f"<style>{_css()}</style><script>{plotly_js}</scr" + "ipt></head><body>")
    nav = [("overview", "Overview"), ("decisions", "Decisions"), ("rules", "Rules"), ("checker", "Checker"),
           ("cost-latency", "Cost and latency"), ("cases", "Cases")]
    p.append('<header class="appbar"><div class="wrap"><div class="brand"><span class="mark"></span>Dispute triage</div>'
             '<nav class="nav" aria-label="Sections">'
             + "".join(f'<a href="#{k}">{_esc(t)}</a>' for k, t in nav) + "</nav></div></header>")
    p.append('<main class="wrap">')
    meta = [
        ("Run id", run.run_id, True),
        ("Model", run.model, False),
        ("Region", run.region or "Not recorded", False),
        ("Date", run.when, False),
        ("Mode", run.mode, False),
        ("Backend", run.backend, False),
    ]
    p.append('<div class="runhead"><h1>Dispute triage dashboard</h1>'
             '<p class="tagline">Ergo decides. People supervise in Amazon Quick.</p>'
             '<dl class="meta">'
             + "".join(f'<div><dt>{_esc(k)}</dt><dd{" class=mono" if mono else ""}>{_esc(v)}</dd></div>'
                       for k, v, mono in meta) + "</dl>")
    if run.is_mock:
        p.append('<div class="banner">MOCK RUN. These results come from a simple rule script, not from '
                 "Amazon Ergo. They only show that the pipeline works. Do not quote them as model results.</div>")
    p.append("</div>")

    p.append('<section id="overview"><div class="sec-h"><h2>Key numbers</h2>'
             f'<p class="sec-note">{run.metrics["n"]} cases</p></div>' + kpi_cards(run) + "</section>")

    p.append('<section id="decisions"><div class="sec-h"><h2>Decisions and quality</h2>'
             '<p class="sec-note">What the model decided, and how that compares with the labels.</p></div><div class="grid">')
    p.append(_card(figs, "accuracy_by_decision", "Accuracy by label",
                   "Share of the cases with each label that the model got right."))
    p.append(_card(figs, "confusion_matrix", "Confusion matrix",
                   "Rows are the label and columns are the model decision. Blue cells are correct, red cells are misses."))
    p.append(_card(figs, "routing_mix", "Routing mix: model decision vs label",
                   "How many cases the model sent to each decision, next to the label counts."))
    p.append(_card(figs, "confidence_histogram", "Confidence",
                   "Cases below the review threshold go to the review queue."))
    p.append("</div></section>")

    p.append('<section id="rules"><div class="sec-h"><h2>Policy rules</h2>'
             '<p class="sec-note">Which rule decided each case, and where the case went next.</p></div>')
    p.append('<div class="grid"><div class="card full">' + _card_inner(
        figs, "rule_breakdown", "Cases by rule and route", "Accepted cases stand. The rest go to a person.")
        + "</div></div>")
    p.append('<div style="height:16px"></div>' + rules_section(run) + "</section>")

    p.append('<section id="checker"><div class="sec-h"><h2>Checker</h2>'
             '<p class="sec-note">A second opinion from the written rules, enforced outside the model.</p></div>'
             + checker_section(run) + "</section>")

    p.append('<section id="cost-latency"><div class="sec-h"><h2>Cost and latency</h2>'
             '<p class="sec-note">Costs are list price estimates from the token counts Bedrock returns.</p></div><div class="grid">')
    p.append(_card(figs, "cost_distribution", "Cost per case", "Spread of the list price cost of each case."))
    p.append(_card(figs, "latency_distribution", "Latency per case", "Time per case, with the p50 and p95 marked."))
    p.append("</div>")
    p.append('<div class="sub-h">Tool usage</div><div class="grid">')
    p.append(_card(figs, "tool_calls_per_case", "Tool calls per case", "Lookup tool calls the model made for each case."))
    p.append(_card(figs, "tools_used_frequency", "Tools used", "How many cases used each lookup tool."))
    p.append("</div>")
    if "run_trend" in figs:
        p.append(f'<div class="sub-h">Run over run ({len(runs)} runs)</div><div class="grid">')
        full = "run_cost_trend" not in figs
        p.append(_card(figs, "run_trend", "Accuracy, validity and review share", "One point per run.", full=full))
        if "run_cost_trend" in figs:
            p.append(_card(figs, "run_cost_trend", "Total cost per run", "List price total of each run."))
        p.append("</div>")
    p.append("</section>")

    p.append('<section id="cases"><div class="sec-h"><h2>Cases</h2>'
             '<p class="sec-note">Review queue and mismatches are one click away.</p></div>'
             + cases_section(run) + "</section>")
    p.append('<footer>Costs are list price estimates from the token counts Bedrock returns. '
             "Labels come from the rule checker in labels.py. Synthetic data only.</footer>")
    p.append(f"</main><script>{JS}</scr" + "ipt></body></html>")
    return "".join(p)
