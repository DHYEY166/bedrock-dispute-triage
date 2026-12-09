import asyncio
import io
import json
import os
import shutil

import openpyxl
import pytest

from conftest import ROOT
from dispute_triage.cli import main
from dispute_triage.dashboard import generate_dashboard, load_runs
from dispute_triage.labels import matching_rules
from dispute_triage.mcp_server import Store, build_server
from dispute_triage.quickconnect import build_config, quick_connect


def cli_args(tmp_path, *extra):
    return [
        "--input", str(ROOT / "data" / "disputes.csv"),
        "--policy", str(ROOT / "data" / "policy.md"),
        "--output", str(tmp_path / "results.csv"),
        "--export-dir", str(tmp_path / "export"),
        *extra,
    ]


@pytest.fixture(scope="module")
def run_dir(tmp_path_factory):
    """One mock run with the dashboard and the Quick pack."""
    d = tmp_path_factory.mktemp("run")
    code = main(["run", *cli_args(d, "--mock"), "--report", str(d / "report.md")])
    assert code == 0
    return d


def test_dashboard_html_is_self_contained_and_has_sections(run_dir):
    html = (run_dir / "dashboard" / "dashboard.html").read_text(encoding="utf-8")
    assert "<script src=" not in html
    assert "plotly.js" in html  # the library is inlined
    for text in ["Dispute triage dashboard", "MOCK RUN", "Key numbers", "Accuracy", "JSON validity",
                 "Cost per case", "Total cost", "To review", "Latency p50 / p95",
                 "Accuracy by label", "Confusion matrix", "Routing mix", "Confidence",
                 "review threshold", "Review queue", "Mismatches"]:
        assert text in html, text


def test_png_charts_exist(run_dir):
    pngs = list((run_dir / "dashboard" / "png").glob("*.png"))
    names = {p.name for p in pngs}
    assert {"accuracy_by_decision.png", "confusion_matrix.png", "routing_mix.png",
            "confidence_histogram.png"} <= names
    assert all(p.stat().st_size > 1000 for p in pngs)


def test_quick_pack_has_exactly_two_files_and_sheets(run_dir):
    packs = list((run_dir / "quick_pack").iterdir())
    assert len(packs) == 1
    files = sorted(p.name for p in packs[0].iterdir())
    assert files == ["dashboard.pdf", "quick_pack.xlsx"]
    assert (packs[0] / "dashboard.pdf").read_bytes().startswith(b"%PDF")
    wb = openpyxl.load_workbook(packs[0] / "quick_pack.xlsx")
    assert wb.sheetnames == ["Results", "Review queue", "Summary", "Tool trace", "Policy"]
    ws = wb["Results"]
    assert ws.freeze_panes == "A2"
    assert ws.max_row == 41  # header + 40 cases
    assert wb["Policy"].max_row > 10


def test_run_prints_next_step(tmp_path, capsys):
    assert main(["triage", *cli_args(tmp_path, "--mock", "--limit", "2", "--no-png")]) == 0
    out = capsys.readouterr().out
    assert "Quick pack:" in out
    assert "Connect Quick: run `dispute-triage quick-connect` (see docs/quick-setup.md)." in out
    assert "Browser-only? Drag the two files in" in out


def test_dashboard_command_over_existing_runs(run_dir):
    out = run_dir / "again"
    code = main(["dashboard", "--export-dir", str(run_dir / "export"), "--out-base", str(out),
                 "--policy", str(ROOT / "data" / "policy.md"), "--no-png"])
    assert code == 0
    assert (out / "dashboard" / "dashboard.html").exists()
    assert list((out / "quick_pack").glob("*/quick_pack.xlsx"))


def test_multiple_runs_add_trend(run_dir, tmp_path):
    shutil.copytree(run_dir / "export", tmp_path / "export")
    assert main(["triage", *cli_args(tmp_path, "--mock", "--limit", "5", "--no-dashboard")]) == 0
    runs = load_runs(str(tmp_path / "export"))
    assert len(runs) == 2
    res = generate_dashboard(str(tmp_path / "export"), out_dir=str(tmp_path / "dash"), png=False)
    html = open(res["html"], encoding="utf-8").read()
    assert "Run over run (2 runs)" in html


def test_s3_upload_includes_pack_and_manifests(tmp_path):
    from unittest.mock import MagicMock, patch

    s3 = MagicMock()
    with patch("boto3.client", return_value=s3):
        code = main(["triage", *cli_args(tmp_path, "--mock", "--limit", "3", "--no-png")])
        assert code == 0
    # mock never uploads. Use the fake bedrock path instead.
    from conftest import FakeBackend, good_json

    s3 = MagicMock()
    with patch("dispute_triage.cli.BedrockBackend", return_value=FakeBackend([good_json()] * 3)), \
            patch("boto3.client", return_value=s3):
        code = main(["triage", *cli_args(tmp_path, "--limit", "3", "--no-png", "--s3-bucket", "my-bucket")])
    assert code == 0
    keys = [c.kwargs["Key"] for c in s3.put_object.call_args_list]
    assert any(k.startswith("dispute-triage/manifests/") for k in keys)
    assert any("/quick_pack/run_id=" in k and k.endswith("quick_pack.xlsx") for k in keys)
    assert any("/quick_pack/run_id=" in k and k.endswith("dashboard.pdf") for k in keys)


def test_matching_rules_agree_with_labels():
    import csv

    from dispute_triage.labels import label_case

    for row in csv.DictReader(open(ROOT / "data" / "disputes.csv", encoding="utf-8")):
        assert matching_rules(row)[0]["outcome"] == label_case(row)


# ---------------------------------------------------------------- MCP


def call(server, name, args=None):
    res = asyncio.run(server.call_tool(name, args or {}))
    data = res.structured_content
    if isinstance(data, dict) and set(data) == {"result"}:
        data = data["result"]
    return res, data


@pytest.fixture()
def server(run_dir):
    return build_server(Store(export_dir=str(run_dir / "export"),
                              cases=str(ROOT / "data" / "disputes.csv"),
                              policy=str(ROOT / "data" / "policy.md")))


def test_mcp_lists_tools(server):
    names = {t.name for t in asyncio.run(server.list_tools())}
    assert names == {"get_latest_run_summary", "list_runs", "list_review_queue", "get_case",
                     "explain_case", "get_policy", "run_triage",
                     "get_tool_trace", "get_transaction", "get_dispute_history", "get_merchant_profile"}


def test_mcp_read_tools(server):
    _, s = call(server, "get_latest_run_summary")
    assert s["cases"] == 40 and s["mock_run"] is True
    _, runs = call(server, "list_runs")
    assert runs["count"] >= 1
    _, q = call(server, "list_review_queue", {"limit": 3})
    assert q["returned"] <= 3 and q["total_in_queue"] == 6
    _, c = call(server, "get_case", {"case_id": "D-1001"})
    assert c["case"]["dispute_id"] == "D-1001" and "decision" in c["case"]
    _, e = call(server, "explain_case", {"case_id": "D-1005"})
    assert e["rule_that_decides"]["clause"] == "P3"
    assert e["checker_label"] == "escalate_fraud"
    _, p = call(server, "get_policy", {})
    assert "## Rule order" in p["policy"]
    _, missing = call(server, "get_case", {"case_id": "D-9999"})
    assert "error" in missing


def test_mcp_run_triage_mock_and_cap(server, run_dir):
    _, r = call(server, "run_triage", {"limit": 2, "mock": True})
    assert r["cases"] == 2 and r["mock_run"] is True
    _, r = call(server, "run_triage", {"limit": 500, "mock": True})
    assert r["cases"] == 40 and r["cases_requested_after_cap"] == 50


# ---------------------------------------------------------------- quick-connect


def test_quick_connect_config_paths_and_clipboard(tmp_path):
    copied = []
    printed = []
    text, tool = quick_connect(str(ROOT), str(tmp_path / "export"), python_exe="/opt/venv/bin/python",
                               out=printed.append, copier=lambda t: copied.append(t) or "pbcopy")
    cfg = json.loads(text)
    server = cfg["mcpServers"]["dispute-triage"]
    assert server["command"] == "/opt/venv/bin/python"
    assert server["args"] == ["-m", "dispute_triage.mcp_server"]
    assert server["env"]["DISPUTE_TRIAGE_EXPORT_DIR"] == os.path.abspath(tmp_path / "export")
    assert server["env"]["DISPUTE_TRIAGE_POLICY"] == os.path.join(str(ROOT), "data", "policy.md")
    assert copied == [text] and tool == "pbcopy"
    joined = "\n".join(printed)
    assert "Paste JSON" in joined and "Copied to the clipboard" in joined


def test_quick_connect_without_clipboard_tool(tmp_path):
    printed = []
    _, tool = quick_connect(str(ROOT), str(tmp_path), out=printed.append, copier=lambda t: None)
    assert tool is None
    assert "Copy the JSON above yourself" in "\n".join(printed)


def test_quick_connect_cli(capsys):
    assert main(["quick-connect"]) == 0
    out = capsys.readouterr().out
    start = out.index("{")
    end = out.rindex("}") + 1
    json.loads(out[start:end])
