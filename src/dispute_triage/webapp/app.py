"""The app shell: page setup, the sidebar, and the choice of page."""
from __future__ import annotations

import os

import streamlit as st

from dispute_triage import ui_core
from dispute_triage.policy_engine import PolicyConfigError, load_rules
from dispute_triage.webapp import pages, style

DEFAULT_EXPORT_DIR = "out"
KEEP_PREFIXES = ("case_", "j_", "whatif_", "cmp_", "f_", "run_pick", "play_mode", "live_result", "_")


def keep_alive() -> None:
    """Streamlit forgets the value of a widget that is not drawn. Re-save them so edits survive a page change."""
    for key in list(st.session_state.keys()):
        if key.startswith(KEEP_PREFIXES):
            st.session_state[key] = st.session_state[key]


def sidebar() -> str:
    st.session_state.setdefault("page", pages.PAGES[0])
    st.session_state.setdefault("export_dir", os.environ.get("DISPUTE_TRIAGE_EXPORT_DIR", DEFAULT_EXPORT_DIR))
    with st.sidebar:
        st.markdown('<div class="brand"><span class="mark"></span>Dispute triage</div>'
                    '<div class="side-note">Northwind Bank, synthetic data</div>', unsafe_allow_html=True)
        st.radio("Page", pages.PAGES, key="page", label_visibility="collapsed")
        st.text_input("Runs folder", key="export_dir",
                      help="A folder with results/run_id=... inside. Folders inside it are searched too. "
                           "Separate several folders with commas.")
        st.caption("Rules P1 to P9 come from data/policy_rules.yaml. Live mode is the only part that calls AWS.")
    return str(st.session_state["export_dir"])


def main() -> None:
    st.set_page_config(page_title="Dispute triage", layout="wide", initial_sidebar_state="expanded")
    st.markdown(style.css(), unsafe_allow_html=True)
    keep_alive()
    export_dir = sidebar()
    try:
        rules = load_rules()
    except PolicyConfigError as e:
        st.error(f"The rules file could not be read: {e}")
        return
    folders = [p.strip() for p in export_dir.split(",") if p.strip()]
    runs = ui_core.load_all_runs(folders)
    page = st.session_state["page"]
    if page == "Overview":
        pages.overview(runs, rules, export_dir)
    elif page == "Try a case":
        pages.playground(runs, rules)
    elif page == "Policy explorer":
        pages.policy_explorer(rules)
    else:
        pages.run_compare(runs)
