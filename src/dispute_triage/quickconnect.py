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


AWS_ENV_KEYS = ("AWS_PROFILE", "AWS_REGION", "AWS_DEFAULT_REGION")


def aws_env(profile: Optional[str] = None, environ: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    """AWS settings to pass to the MCP server, so live runs can find aws login credentials.

    Only profile names and Region names are copied. Keys and tokens are never copied.
    """
    environ = os.environ if environ is None else environ
    out: Dict[str, str] = {}
    for key in AWS_ENV_KEYS:
        value = (environ.get(key) or "").strip()
        if value:
            out[key] = value
    if profile:
        out["AWS_PROFILE"] = profile
    return out


def build_config(python_exe: str, repo_dir: str, export_dir: str, extra_env: Optional[Dict[str, str]] = None) -> Dict[str, object]:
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
                    **(extra_env or {}),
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


STEPS = """Next steps in the Amazon Quick desktop app (Customize > Connectors > Create opens the "Add MCP" dialog):
  1. Open the Add MCP dialog. It has the tabs Local, Import and Remote.
  2. Main path: choose the Local tab, click "Paste JSON", and paste the config (it is on your clipboard).
     Check that Name is dispute-triage. Set Timeout to 60 seconds (the server loads chart libraries).
     Click "Test connection", then "Add MCP".
  3. Alternative: choose the Import tab and enter the path of the saved config file as the Config file path.
  4. Last resort: fill in the Local fields by hand:
       Name:      dispute-triage
       Command:   {python}
       Arguments: -m dispute_triage.mcp_server
     and add the environment variables shown in the JSON above with "+ Add variable".
  The Remote tab is not used.
  5. Ask the chat: "Use the dispute-triage tools. Summarize the latest run."

For live (non-mock) runs the config must include AWS_PROFILE. This command copies AWS_PROFILE, AWS_REGION and
AWS_DEFAULT_REGION from your shell, or use --profile <name>. The aws login session lasts up to 12 hours.
If Quick live runs fail with credential errors, rerun: aws login --profile <name>

This command does not change any Quick settings."""


def quick_connect(
    repo_dir: str,
    export_dir: str,
    python_exe: Optional[str] = None,
    out: Callable[[str], None] = print,
    copier: Callable[[str], Optional[str]] = copy_to_clipboard,
    write_to: Optional[str] = None,
    profile: Optional[str] = None,
) -> Tuple[str, Optional[str]]:
    python_exe = python_exe or sys.executable
    text = config_text(build_config(python_exe, repo_dir, export_dir, aws_env(profile)))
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
