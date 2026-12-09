"""Build the MCP config for the Amazon Quick desktop app and copy it to the clipboard.

It only prints the config and copies it. It never writes into Quick's own config files.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from typing import Callable, Dict, List, Optional, Tuple

SERVER_NAME = "dispute-triage"


def build_config(python_exe: str, repo_dir: str, export_dir: str) -> Dict[str, object]:
    """The standard MCP JSON config. Absolute paths, so it works from any working directory."""
    return {
        "mcpServers": {
            SERVER_NAME: {
                "command": os.path.abspath(python_exe),
                "args": ["-m", "dispute_triage.mcp_server"],
                "env": {
                    "DISPUTE_TRIAGE_EXPORT_DIR": os.path.abspath(export_dir),
                    "DISPUTE_TRIAGE_CASES": os.path.join(os.path.abspath(repo_dir), "data", "disputes.csv"),
                    "DISPUTE_TRIAGE_POLICY": os.path.join(os.path.abspath(repo_dir), "data", "policy.md"),
                },
            }
        }
    }


def config_text(config: Dict[str, object]) -> str:
    return json.dumps(config, indent=2) + "\n"


def _clipboard_commands() -> List[List[str]]:
    if sys.platform == "darwin":
        return [["pbcopy"]]
    if os.name == "nt":
        return [["clip"]]
    return [["wl-copy"], ["xclip", "-selection", "clipboard"], ["xsel", "--clipboard", "--input"]]


def copy_to_clipboard(text: str, runner: Optional[Callable[..., object]] = None) -> Optional[str]:
    """Copy text. Return the name of the tool that worked, or None if none did."""
    runner = runner or subprocess.run
    for cmd in _clipboard_commands():
        if runner is subprocess.run and shutil.which(cmd[0]) is None:
            continue
        try:
            runner(cmd, input=text.encode("utf-8"), check=True)
            return cmd[0]
        except Exception:
            continue
    return None


STEPS = """Next steps in the Amazon Quick desktop app:
  1. Open the Quick desktop app.
  2. Go to Customize, then the Connectors tab. Choose Create, then Local connector.
  3. Choose Local. Fill in:
       Command:   {python}
       Arguments: -m dispute_triage.mcp_server
     and add the environment variables shown in the JSON above.
     Or choose Import. For Import, save the JSON in a file and enter the path of that file
     as the Config file path.
  4. Save, then ask the chat: "Use the dispute-triage tools. Summarize the latest run."

The config is on your clipboard if a clipboard tool was found. This command does not change any Quick settings."""


def quick_connect(
    repo_dir: str,
    export_dir: str,
    python_exe: Optional[str] = None,
    out: Callable[[str], None] = print,
    copier: Callable[[str], Optional[str]] = copy_to_clipboard,
    write_to: Optional[str] = None,
) -> Tuple[str, Optional[str]]:
    python_exe = python_exe or sys.executable
    text = config_text(build_config(python_exe, repo_dir, export_dir))
    tool = copier(text)
    out("MCP config for the Amazon Quick desktop app:\n")
    out(text)
    if tool:
        out(f"Copied to the clipboard with {tool}.")
    else:
        out("Could not use the clipboard. Copy the JSON above yourself.")
    if write_to:
        path = os.path.abspath(write_to)
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        out(f"Wrote the config to {path}")
        out("Use this path as the Config file path if you choose Import in Quick.")
    out(STEPS.format(python=os.path.abspath(python_exe)))
    return text, tool
