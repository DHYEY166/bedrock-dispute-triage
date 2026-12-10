"""Raw reply log.

One JSON object per line in out/raw_replies/<run_id>.jsonl with the keys
dispute_id, stage, attempt and text. Stages: "triage", "agent_final", "extraction", "checker_retry".
attempt starts at 1 for each stage of a case, and the repair retry is attempt 2.

Writing never stops a run. If the file cannot be written, a warning is logged once and the log turns off.
"""
from __future__ import annotations

import json
import logging
import threading
from pathlib import Path
from typing import Union

log = logging.getLogger("dispute_triage")


class RawLog:
    def __init__(self, path: Union[str, Path]):
        self.path = Path(path)
        self._lock = threading.Lock()
        self._broken = False

    def write(self, dispute_id: str, stage: str, attempt: int, text: str) -> None:
        line = json.dumps({"dispute_id": str(dispute_id), "stage": stage, "attempt": attempt,
                           "text": text if isinstance(text, str) else str(text)}, ensure_ascii=False)
        with self._lock:
            if self._broken:
                return
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with open(self.path, "a", encoding="utf-8") as f:
                    f.write(line + "\n")
            except OSError as e:
                self._broken = True
                log.warning("raw reply log turned off, cannot write %s: %s", self.path, e)
