"""Parse the token usage of a Bedrock Converse response, including prompt cache fields.

Amazon Ergo supports implicit prompt caching. When caching applies, the Converse usage field
inputTokens counts only the input tokens that were not read from or written to the cache.
The full input is:

    total input tokens = inputTokens + cacheReadInputTokens + cacheWriteInputTokens

Source: https://docs.aws.amazon.com/bedrock/latest/userguide/prompt-caching.html
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict


def _int(usage: Dict[str, Any], key: str) -> int:
    value = usage.get(key)
    try:
        return int(value) if value is not None else 0
    except (TypeError, ValueError):
        return 0


@dataclass
class Usage:
    uncached_input_tokens: int = 0   # usage.inputTokens: input not read from or written to the cache
    cache_read_tokens: int = 0      # usage.cacheReadInputTokens
    cache_write_tokens: int = 0     # usage.cacheWriteInputTokens
    output_tokens: int = 0
    raw: Dict[str, Any] = field(default_factory=dict)

    @property
    def input_tokens(self) -> int:
        """All input tokens sent to the model, cached or not."""
        return self.uncached_input_tokens + self.cache_read_tokens + self.cache_write_tokens

    def __add__(self, other: "Usage") -> "Usage":
        return Usage(
            self.uncached_input_tokens + other.uncached_input_tokens,
            self.cache_read_tokens + other.cache_read_tokens,
            self.cache_write_tokens + other.cache_write_tokens,
            self.output_tokens + other.output_tokens,
            {},
        )


def parse_usage(usage: Any) -> Usage:
    if not isinstance(usage, dict):
        return Usage()
    raw = {k: v for k, v in usage.items() if isinstance(v, (int, float, str, bool))}
    return Usage(
        uncached_input_tokens=_int(usage, "inputTokens"),
        cache_read_tokens=_int(usage, "cacheReadInputTokens"),
        cache_write_tokens=_int(usage, "cacheWriteInputTokens"),
        output_tokens=_int(usage, "outputTokens"),
        raw=raw,
    )
