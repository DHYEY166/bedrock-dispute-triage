"""Nothing may be hard wired to the example cases (owner requirement), written before the code.

The rules and the code must work on any case, not only the 40 + 34 in the data folder.
"""
import csv
import re
from pathlib import Path

import pytest

from conftest import ROOT, dispute_rows, holdout_rows

SRC = ROOT / "src"
SCANNED = sorted(p for p in SRC.rglob("*.py")) + [ROOT / "data" / "policy_rules.yaml"]

HOLDOUT_SPECIFIC = ["J. Ramos", "HP-2290", "deposit hold", "TM-4410", "TM-4411", "TM-7731", "front desk",
                    "game credits", "teenage son"]

# Texts that are part of the policy vocabulary and may appear in code, such as the P5 evidence value.
POLICY_VOCABULARY = {"none provided", "refund already issued by merchant", "signed delivery proof attached",
                     "customer agreed to terms at checkout"}


def read(p: Path) -> str:
    return p.read_text(encoding="utf-8")


def test_the_scan_covers_source_files_and_the_rules_config():
    names = {p.name for p in SCANNED}
    assert {"triage.py", "agent.py", "policy_engine.py", "cli.py", "facts.py", "policy_rules.yaml"} <= names


def test_no_case_id_appears_in_the_source_or_the_rules_config():
    pattern = re.compile(r"\b[DH]-\d{4}\b")
    hits = [(p.relative_to(ROOT).as_posix(), m.group(0)) for p in SCANNED for m in pattern.finditer(read(p))]
    assert hits == []


@pytest.mark.parametrize("needle", HOLDOUT_SPECIFIC)
def test_no_holdout_specific_text_appears_in_the_source_or_the_rules_config(needle):
    hits = [p.relative_to(ROOT).as_posix() for p in SCANNED if needle.lower() in read(p).lower()]
    assert hits == []


def test_no_whole_story_or_evidence_text_from_the_data_is_copied_into_the_source():
    texts = set()
    for r in dispute_rows() + holdout_rows():
        for field in ("customer_narrative", "merchant_evidence"):
            t = " ".join(r[field].lower().split())
            if len(t) >= 15 and t not in POLICY_VOCABULARY:
                texts.add(t)
    assert len(texts) > 40
    # datagen.py is the synthetic data generator, so it legitimately holds the story templates.
    files = [p for p in SCANNED if p.name != "datagen.py"]
    hits = [(p.name, t) for p in files for t in texts if t in " ".join(read(p).lower().split())]
    assert hits == []


def test_the_rules_config_has_no_dispute_specific_values():
    data = read(ROOT / "data" / "policy_rules.yaml")
    for word in ("D-1", "H-2", "C-1", "C-5", "T-1", "T-2"):
        assert word not in data


def test_the_p4_condition_does_not_compare_to_one_evidence_phrase():
    import yaml

    cfg = yaml.safe_load(read(ROOT / "data" / "policy_rules.yaml"))
    p4 = next(r for r in cfg["rules"] if r["id"] == "P4")
    values = [str(c["value"]).lower() for c in p4["conditions"]]
    assert not any("signed" in v and v != "yes" for v in values)
    assert not any("attached" in v for v in values)


def test_the_extraction_prompt_has_no_example_from_the_data():
    from dispute_triage.facts import build_extraction_prompt

    p = build_extraction_prompt({"dispute_id": "Z-1", "customer_narrative": "", "merchant_evidence": ""})
    for needle in HOLDOUT_SPECIFIC:
        assert needle.lower() not in p.lower()
