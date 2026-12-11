"""Launching the app, the optional extra, the theme file and the docs."""
import re
from pathlib import Path

import pytest

from conftest import ROOT
from dispute_triage import cli, theme


def test_the_ui_extra_installs_streamlit():
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    section = text.split("[project.optional-dependencies]")[1].split("\n[")[0]
    assert re.search(r'^ui = \[.*streamlit', section, re.M)
    assert "dev = [" in section


def test_the_app_command_exists_and_reads_its_options():
    args = cli.build_parser().parse_args(["app", "--export-dir", "out/x", "--port", "8600", "--no-browser"])
    assert (args.command, args.export_dir, args.port, args.no_browser) == ("app", "out/x", 8600, True)


def test_the_app_command_starts_streamlit_with_the_theme_and_the_export_folder(monkeypatch, tmp_path):
    seen = {}
    monkeypatch.setattr(cli, "streamlit_installed", lambda: True)
    monkeypatch.setattr(cli, "launch_app", lambda cmd, env: seen.update(cmd=cmd, env=env) or 0)
    assert cli.main(["app", "--export-dir", str(tmp_path), "--port", "8600", "--no-browser"]) == 0
    cmd, env = seen["cmd"], seen["env"]
    assert "streamlit" in cmd and "run" in cmd
    script = Path(cmd[cmd.index("run") + 1])
    assert script.is_file() and script.suffix == ".py"
    assert cmd[cmd.index("--server.port") + 1] == "8600"
    assert cmd[cmd.index("--server.headless") + 1] == "true"
    assert cmd[cmd.index("--theme.primaryColor") + 1] == theme.ACCENT
    assert cmd[cmd.index("--theme.textColor") + 1] == theme.INK
    assert env["DISPUTE_TRIAGE_EXPORT_DIR"] == str(tmp_path.resolve())


def test_without_streamlit_the_command_says_which_extra_to_install(monkeypatch, capsys):
    monkeypatch.setattr(cli, "streamlit_installed", lambda: False)
    assert cli.main(["app"]) == 2
    assert 'pip install -e ".[ui]"' in capsys.readouterr().err


def test_the_launcher_script_exists_and_calls_the_app():
    text = (ROOT / "app" / "triage_app.py").read_text(encoding="utf-8")
    assert "dispute_triage.webapp" in text


def test_the_streamlit_theme_file_uses_the_shared_palette():
    tomllib = pytest.importorskip("tomllib")
    cfg = tomllib.loads((ROOT / ".streamlit" / "config.toml").read_text(encoding="utf-8"))["theme"]
    assert cfg["primaryColor"] == theme.ACCENT
    assert cfg["textColor"] == theme.INK
    assert cfg["backgroundColor"] == theme.BG
    assert cfg["secondaryBackgroundColor"] == theme.SURFACE


def test_the_readme_explains_the_app():
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "dispute-triage app" in text and 'pip install -e ".[ui]"' in text
    assert "streamlit run app/triage_app.py" in text
    for page in ("Overview", "Try a case", "Policy explorer", "Run compare"):
        assert page in text


@pytest.mark.parametrize("path", ["README.md", "docs/app.md", "docs/design.md"])
def test_the_docs_have_no_em_dashes(path):
    assert "\u2014" not in (ROOT / path).read_text(encoding="utf-8")


def test_the_app_guide_covers_modes_and_the_cost_of_live_mode():
    text = (ROOT / "docs" / "app.md").read_text(encoding="utf-8")
    for needle in ("Rules only", "Live Ergo", "AWS_PROFILE", "us-east-1", "synthetic"):
        assert needle in text


def test_the_design_notes_describe_the_trace_states():
    text = (ROOT / "docs" / "design.md").read_text(encoding="utf-8")
    assert "Rule trace" in text and "pass" in text and "fail" in text and "skip" in text


def test_the_app_code_has_no_case_ids_and_no_employer_names():
    pattern = re.compile(r"\b[DH]-\d{4}\b")
    files = list((ROOT / "app").rglob("*.py")) + list((ROOT / "src" / "dispute_triage").rglob("*.py"))
    for p in files:
        text = p.read_text(encoding="utf-8")
        assert not pattern.search(text), p
        for word in ("AcmeCorp", "Globex"):
            assert word.lower() not in text.lower(), p
