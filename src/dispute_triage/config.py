"""Settings. Defaults, then environment variables, then command line flags."""
from __future__ import annotations

import os
from dataclasses import dataclass, replace
from typing import Mapping, Optional

DEFAULT_REGION = "us-east-1"
# US geo cross-Region inference profile. Ergo has no in-Region option.
DEFAULT_MODEL_ID = "us.amazon.ergo-1.0"
# The Ergo model card says to keep this at 8192 or more, because reasoning uses part of it.
DEFAULT_MAX_TOKENS = 8192
DEFAULT_TIMEOUT_S = 120

ENV_REGION = "DISPUTE_TRIAGE_REGION"
ENV_MODEL_ID = "DISPUTE_TRIAGE_MODEL_ID"
ENV_MAX_TOKENS = "DISPUTE_TRIAGE_MAX_TOKENS"


@dataclass(frozen=True)
class Settings:
    region: str = DEFAULT_REGION
    model_id: str = DEFAULT_MODEL_ID
    max_tokens: int = DEFAULT_MAX_TOKENS
    timeout_s: int = DEFAULT_TIMEOUT_S


def settings_from_env(
    env: Optional[Mapping[str, str]] = None,
    region: Optional[str] = None,
    model_id: Optional[str] = None,
    max_tokens: Optional[int] = None,
) -> Settings:
    """Build Settings. Explicit arguments win over the environment."""
    env = os.environ if env is None else env
    s = Settings(
        region=env.get(ENV_REGION) or DEFAULT_REGION,
        model_id=env.get(ENV_MODEL_ID) or DEFAULT_MODEL_ID,
        max_tokens=int(env.get(ENV_MAX_TOKENS) or DEFAULT_MAX_TOKENS),
    )
    if region:
        s = replace(s, region=region)
    if model_id:
        s = replace(s, model_id=model_id)
    if max_tokens:
        s = replace(s, max_tokens=max_tokens)
    return s
