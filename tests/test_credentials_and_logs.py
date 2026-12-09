import logging
from unittest.mock import patch

import pytest
from botocore.exceptions import MissingDependencyException, NoCredentialsError, ProfileNotFound

from conftest import ROOT


def args(tmp_path, *extra):
    return [
        "--input", str(ROOT / "data" / "disputes.csv"),
        "--policy", str(ROOT / "data" / "policy.md"),
        "--output", str(tmp_path / "results.csv"),
        "--export-dir", str(tmp_path / "export"),
        *extra,
    ]
from dispute_triage.cli import main, silence_chart_logs


@pytest.mark.parametrize("exc", [
    MissingDependencyException(msg='Using the login credential provider requires an additional '
                                         'dependency. You will need to pip install "botocore[crt]" before proceeding.'),
    NoCredentialsError(),
    ProfileNotFound(profile="nope"),
])
def test_credential_problems_print_friendly_message(tmp_path, capsys, exc):
    with patch("boto3.client", side_effect=exc):
        code = main(["run", *args(tmp_path, "--limit", "1"), "--report", str(tmp_path / "report.md")])
    err = capsys.readouterr().err
    assert code == 2
    assert "Could not load AWS credentials." in err
    assert "aws login --profile <name>" in err
    assert "export AWS_PROFILE=<name>" in err
    assert 'pip install "boto3[crt]"' in err
    assert "Traceback" not in err


def test_chart_loggers_are_silenced():
    names = ["kaleido", "choreographer", "logistro", "chrome_wrapper"]
    old = {n: logging.getLogger(n).level for n in names}
    try:
        silence_chart_logs()
        for n in names:
            assert logging.getLogger(n).level == logging.WARNING
    finally:
        for n, level in old.items():
            logging.getLogger(n).setLevel(level)


def test_kaleido_session_starts_one_server():
    from dispute_triage.dashboard import kaleido_session

    with patch("kaleido.start_sync_server") as start, patch("kaleido.stop_sync_server") as stop:
        with kaleido_session():
            pass
    assert start.call_count == 1 and stop.call_count == 1
