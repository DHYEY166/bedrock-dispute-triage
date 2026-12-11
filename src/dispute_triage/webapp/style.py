"""The look of the app. Every color and the font come from theme.py, the same file the dashboard uses."""
from __future__ import annotations

from dispute_triage import theme

_TEMPLATE = r"""
<style>
:root{--ink:__INK__;--text:__TEXT__;--muted:__MUTED__;--subtle:__SUBTLE__;--line:__LINE__;--line-strong:__LINE_STRONG__;
--bg:__BG__;--surface:__SURFACE__;--card:__CARD__;--accent:__ACCENT__;--accent-dark:__ACCENT_DARK__;--accent-soft:__ACCENT_SOFT__;
--success:__SUCCESS__;--success-soft:__SUCCESS_SOFT__;--warning:__WARNING__;--warning-soft:__WARNING_SOFT__;
--danger:__DANGER__;--danger-soft:__DANGER_SOFT__;--font:__FONT__;--mono:__MONO__}
html,body,.stApp,button,input,textarea,select,p,label,li,h1,h2,h3,h4,td,th,summary{font-family:var(--font)}
[data-testid="stIconMaterial"],.material-symbols-rounded,.material-icons{font-family:"Material Symbols Rounded"!important}
.stApp{background:var(--bg);color:var(--text)}
.block-container{max-width:1240px;padding-top:2.4rem;padding-bottom:4rem}
header[data-testid="stHeader"]{background:transparent}
.stAppDeployButton,#MainMenu{display:none}
h1,h2,h3,h4{color:var(--ink);letter-spacing:-.01em}
[data-testid="stSidebar"]{background:var(--card);border-right:1px solid var(--line)}
[data-testid="stSidebar"] .brand{display:flex;align-items:center;gap:10px;font-weight:650;color:var(--ink);font-size:16px;margin:4px 0 2px}
.brand .mark{width:10px;height:10px;border-radius:2px;background:var(--accent);display:inline-block}
.side-note{color:var(--muted);font-size:12.5px;margin:2px 0 14px}
[data-testid="stSidebar"] [role="radiogroup"]{gap:2px}
[data-testid="stSidebar"] [role="radiogroup"] label{padding:7px 10px;border-radius:8px;border:1px solid transparent}
[data-testid="stSidebar"] [role="radiogroup"] label:hover{background:var(--surface)}
[data-testid="stSidebar"] [role="radiogroup"] label:has(input:checked){background:var(--accent-soft);border-color:var(--accent)}
[data-testid="stSidebar"] [role="radiogroup"] label:has(input:checked) p{color:var(--accent);font-weight:600}
[data-testid="stSidebar"] [role="radiogroup"] label>div:first-child{display:none}
.page-head{margin:0 0 18px}
.page-head h1{font-size:26px;line-height:1.25;margin:0;font-weight:650}
.page-head p{color:var(--muted);margin:4px 0 0;font-size:14.5px}
.meta{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));margin:0 0 16px;background:var(--card);border:1px solid var(--line);border-radius:10px;overflow:hidden}
.meta div{padding:11px 16px;border-right:1px solid var(--line);min-width:0}
.meta div:last-child{border-right:0}
.meta dt{font-size:11px;text-transform:uppercase;letter-spacing:.06em;color:var(--muted);font-weight:600;margin:0}
.meta dd{margin:3px 0 0;color:var(--ink);font-weight:550;overflow-wrap:anywhere;font-size:13.5px}
.meta dd.mono{font-family:var(--mono);font-size:12px}
.banner{padding:11px 16px;border-radius:8px;margin:0 0 14px;font-weight:550;background:var(--warning-soft);border:1px solid rgba(180,83,9,.3);color:var(--warning);font-size:13.5px}
.banner.info{background:var(--accent-soft);border-color:rgba(29,78,216,.25);color:var(--accent)}
.kpis{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px;margin:0 0 18px}
.kpi{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px 16px;box-shadow:0 1px 2px rgba(15,23,42,.04)}
.kpi-l{color:var(--muted);font-size:11.5px;text-transform:uppercase;letter-spacing:.06em;font-weight:600}
.kpi-v{font-size:26px;line-height:1.2;font-weight:650;color:var(--ink);margin-top:6px;font-variant-numeric:tabular-nums;letter-spacing:-.01em}
.kpi-v.small{font-size:20px;padding-top:4px}
.kpi-s{color:var(--muted);font-size:12.5px;margin-top:4px}
.sec-h{margin:22px 0 8px;font-size:12px;text-transform:uppercase;letter-spacing:.06em;color:var(--muted);font-weight:650}
.card-h{font-size:14px;font-weight:600;color:var(--ink);margin:0}
.card-s{color:var(--muted);font-size:12.5px;margin:2px 0 4px}
[data-testid="stVerticalBlockBorderWrapper"]{border-radius:10px}
[data-testid="stExpander"]{background:var(--card);border:1px solid var(--line)!important;border-radius:10px;box-shadow:0 1px 2px rgba(15,23,42,.04)}
[data-testid="stExpander"] summary{font-weight:550;color:var(--ink)}
[data-testid="stExpander"] summary:hover{color:var(--accent)}
.stButton>button,.stDownloadButton>button{border-radius:8px;border:1px solid var(--line-strong);font-weight:550}
.stButton>button[kind="primary"]{background:var(--accent);border-color:var(--accent);color:#fff}
.stButton>button[kind="primary"]:hover{background:var(--accent-dark);border-color:var(--accent-dark)}
.stTabs [data-baseweb="tab"]{font-weight:550}
.pill{display:inline-block;padding:1px 9px;border-radius:999px;font-size:12px;font-weight:600;line-height:1.6;white-space:nowrap}
.pill.ok{background:var(--success-soft);color:var(--success)}
.pill.warn{background:var(--warning-soft);color:var(--warning)}
.pill.bad{background:var(--danger-soft);color:var(--danger)}
.pill.neutral{background:var(--surface);color:var(--muted)}
.pill.accent{background:var(--accent-soft);color:var(--accent)}
.mono{font-family:var(--mono);font-size:12.5px;color:var(--ink)}
.muted{color:var(--muted)}
mark.q{background:rgba(180,83,9,.16);color:var(--ink);padding:1px 3px;border-radius:3px;border-bottom:2px solid var(--warning)}
.detail-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:22px;padding:4px 2px}
.detail-grid h4{margin:0 0 6px;font-size:11px;text-transform:uppercase;letter-spacing:.06em;color:var(--muted);font-weight:650}
.detail-grid h4:not(:first-child){margin-top:16px}
.detail-grid p{margin:0 0 6px;overflow-wrap:anywhere;font-size:13.5px}
.stButton>button:disabled,[data-testid="stBaseButton-primary"]:disabled{opacity:.45;cursor:not-allowed}
.kv{display:block;margin:0 0 14px 0;font-size:13px}
.kv dt{color:var(--muted);font-size:12px;margin-top:8px}.kv dd{margin:1px 0 0 0;color:var(--ink);overflow-wrap:anywhere;font-family:var(--mono);font-size:12px}
.fact{border:1px solid var(--line);border-radius:8px;padding:8px 10px;margin:0 0 8px;background:var(--bg)}
.fact .fh{display:flex;gap:8px;align-items:center;flex-wrap:wrap;font-size:12.5px}
.fact .fn{font-family:var(--mono);color:var(--ink);font-size:12px}
.fact .fq{margin:6px 0 0;font-size:12.5px;color:var(--muted);font-style:italic}
.fact .fe{margin:6px 0 0;font-size:12.5px;color:var(--danger);font-weight:550}
.mini{margin:0;padding:0;list-style:none;font-size:12.5px}
.mini li{display:flex;gap:8px;align-items:baseline;padding:2px 0}
.mini .ms{font-family:var(--mono);font-size:12px;color:var(--ink);min-width:26px}
.mini .st{font-size:11.5px;font-weight:600}
.mini .pass .st{color:var(--success)}.mini .fail .st{color:var(--danger)}.mini .skip{opacity:.5}
.mini .skip .st{color:var(--muted)}
/* rule trace */
.trace{margin:6px 0 4px}
.step{display:grid;grid-template-columns:30px minmax(0,1fr);gap:12px;position:relative;padding-bottom:10px}
.step:not(:last-child)::before{content:"";position:absolute;left:14px;top:30px;bottom:-2px;width:2px;background:var(--line)}
.step .dot{width:30px;height:30px;border-radius:50%;display:flex;align-items:center;justify-content:center;font-size:13px;font-weight:700;background:var(--card);border:2px solid var(--line-strong);color:var(--muted);z-index:1}
.step.pass .dot{background:var(--success);border-color:var(--success);color:#fff}
.step.fail .dot{background:var(--danger-soft);border-color:rgba(185,28,28,.45);color:var(--danger)}
.step.skip .dot{border-style:dashed;color:var(--subtle)}
.step-card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:9px 14px;min-width:0}
.step.deciding .step-card{border-color:var(--accent);background:var(--accent-soft);box-shadow:0 0 0 3px rgba(29,78,216,.12)}
.step.skip .step-card{background:var(--surface);opacity:.62}
.step-h{display:flex;gap:10px;align-items:center;flex-wrap:wrap}
.step-h .rid{font-weight:700;color:var(--ink);font-family:var(--mono);font-size:13px}
.step-h .state{margin-left:auto;font-size:12px;font-weight:600;color:var(--muted)}
.step.pass .state{color:var(--success)}.step.fail .state{color:var(--danger)}
.step-d{color:var(--muted);font-size:12.5px;margin:4px 0 0}
.conds{list-style:none;margin:6px 0 0;padding:0;font-size:12.5px}
.conds li{display:flex;gap:8px;padding:1px 0;align-items:baseline;color:var(--text)}
.conds .g{width:14px;font-weight:700;flex:none}
.conds li.ok .g{color:var(--success)}.conds li.no .g{color:var(--danger)}
.conds .act{margin-left:auto;color:var(--muted);font-family:var(--mono);font-size:11.5px;white-space:nowrap}
.verdict{display:flex;align-items:center;gap:14px;flex-wrap:wrap;background:var(--card);border:1px solid var(--line);border-left:4px solid var(--accent);border-radius:10px;padding:14px 18px;margin:0 0 14px;box-shadow:0 1px 2px rgba(15,23,42,.04)}
.verdict .v-l{font-size:11px;text-transform:uppercase;letter-spacing:.06em;color:var(--muted);font-weight:650}
.verdict .v-d .pill{font-size:15px;padding:3px 14px}
.verdict .v-r{color:var(--muted);font-size:13px;flex:1 1 220px}
.whatif{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px 16px;margin:8px 0 10px}
.whatif[data-changed="true"]{border-left:4px solid var(--warning)}
.whatif[data-changed="false"]{border-left:4px solid var(--success)}
.whatif .w-t{font-weight:600;color:var(--ink);margin:0 0 6px}
.strip{display:flex;gap:6px;flex-wrap:wrap;margin-top:6px}
.rchip{font-family:var(--mono);font-size:12px;font-weight:600;padding:2px 9px;border-radius:6px;border:1px solid var(--line-strong);background:var(--card);color:var(--muted)}
.rchip.pass{background:var(--success-soft);border-color:var(--success);color:var(--success)}
.rchip.fail{background:var(--danger-soft);border-color:rgba(185,28,28,.4);color:var(--danger)}
.rchip.skip{opacity:.5;border-style:dashed}
.rchip.deciding{outline:2px solid var(--accent);outline-offset:1px}
.flips{margin:0;padding-left:18px;font-size:13px}
.flips li{margin:2px 0}
/* live */
.live-result{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:16px 18px;margin:8px 0;box-shadow:0 1px 2px rgba(15,23,42,.04)}
.live-result h4{margin:14px 0 6px;font-size:11px;text-transform:uppercase;letter-spacing:.06em;color:var(--muted);font-weight:650}
.live-result h4:first-child{margin-top:0}
.live-row{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin:0 0 4px}
.live-text{background:var(--bg);border:1px solid var(--line);border-radius:8px;padding:10px 12px;font-size:13.5px;margin:0 0 8px;overflow-wrap:anywhere}
.live-cost{display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:0;margin:10px 0 0;border:1px solid var(--line);border-radius:10px;overflow:hidden;background:var(--card)}
.live-cost div{padding:10px 14px;border-right:1px solid var(--line)}
.live-cost div:last-child{border-right:0}
.live-cost b{display:block;font-size:11px;text-transform:uppercase;letter-spacing:.06em;color:var(--muted);font-weight:650}
.live-cost span{color:var(--ink);font-weight:600;font-variant-numeric:tabular-nums}
.live-cost span.model-id{white-space:nowrap;font-family:var(--mono);font-size:12px}
.setup{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px 18px;margin:4px 0 12px}
.setup ol{margin:6px 0 0;padding-left:20px}
.setup code{font-family:var(--mono);font-size:12.5px;background:var(--surface);padding:1px 6px;border-radius:4px}
/* policy explorer */
.order{display:flex;gap:6px;flex-wrap:wrap;align-items:center;margin:0 0 14px}
.order .arrow{color:var(--subtle)}
.order .rchip{font-size:13px;padding:3px 11px}
.cond-list{margin:4px 0 10px;padding-left:18px;font-size:13.5px}
.cond-list li{margin:2px 0;font-family:var(--mono);font-size:12.5px;color:var(--ink)}
.example{background:var(--bg);border:1px solid var(--line);border-radius:8px;padding:10px 14px;margin:6px 0 8px;font-size:13.5px}
.example .eh{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin-bottom:6px}
/* compare */
.tiles{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:12px;margin:0 0 16px}
.tile{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px 16px}
.tile b{display:block;font-size:11px;text-transform:uppercase;letter-spacing:.06em;color:var(--muted);font-weight:650}
.tile span{font-size:24px;font-weight:650;color:var(--ink);font-variant-numeric:tabular-nums}
.tile.bad span{color:var(--warning)}.tile.good span{color:var(--success)}
.vs{width:100%;border-collapse:collapse;font-size:13.5px;background:var(--card);border:1px solid var(--line);border-radius:10px;overflow:hidden}
.vs th,.vs td{padding:8px 14px;border-bottom:1px solid var(--line);text-align:left}
.vs th{background:var(--surface);color:var(--muted);font-size:11.5px;text-transform:uppercase;letter-spacing:.05em;font-weight:650}
.vs td.n{text-align:right;font-variant-numeric:tabular-nums}
.vs td.better{color:var(--success);font-weight:650}
@media (max-width:1000px){.kpis{grid-template-columns:repeat(2,minmax(0,1fr))}.detail-grid{grid-template-columns:1fr}.tiles{grid-template-columns:repeat(2,minmax(0,1fr))}}
</style>
"""


def css() -> str:
    """The style block for the whole app."""
    reps = {
        "__INK__": theme.INK, "__TEXT__": theme.TEXT, "__MUTED__": theme.MUTED, "__SUBTLE__": theme.SUBTLE,
        "__LINE__": theme.LINE, "__LINE_STRONG__": theme.LINE_STRONG, "__BG__": theme.BG, "__SURFACE__": theme.SURFACE,
        "__CARD__": theme.CARD, "__ACCENT__": theme.ACCENT, "__ACCENT_DARK__": theme.ACCENT_DARK,
        "__ACCENT_SOFT__": theme.ACCENT_SOFT, "__SUCCESS__": theme.SUCCESS, "__SUCCESS_SOFT__": theme.SUCCESS_SOFT,
        "__WARNING__": theme.WARNING, "__WARNING_SOFT__": theme.WARNING_SOFT, "__DANGER__": theme.DANGER,
        "__DANGER_SOFT__": theme.DANGER_SOFT, "__FONT__": theme.FONT_STACK, "__MONO__": theme.MONO_STACK,
    }
    out = _TEMPLATE
    for k, v in reps.items():
        out = out.replace(k, v)
    return out.replace("\n", "")
