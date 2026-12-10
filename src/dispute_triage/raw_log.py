"""Raw reply log (phase 3). STUB for the red phase.

One JSON object per line in out/raw_replies/<run_id>.jsonl with the keys
dispute_id, stage, attempt and text. Stages: "triage", "agent_final", "extraction", "checker_retry".
attempt starts at 1 for each stage of a case, and the repair retry is attempt 2.
"""
from __future__ import annotations

from pathlib import Path
from typing import Union


class RawLog:
    def __init__(self, path: Union[str, Path]):
        self.path = Path(path)

    def write(self, dispute_id: str, stage: str, attempt: int, text: str) -> None:
        return None
