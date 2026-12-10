"""Token prices for the Ergo inference profiles.

USD per 1M tokens, Standard tier, as listed on the Amazon Ergo-1.0 model card:
https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-amazon-ergo-1-0.html
Prices can change. Check the model card and your own bill.
"""
from __future__ import annotations

from typing import Dict, Optional, Tuple

PRICES_PER_1M: Dict[str, Tuple[float, float]] = {
    "us.amazon.ergo-1.0": (1.10, 3.30),
    "global.amazon.ergo-1.0": (1.00, 3.00),
}


# USD per 1M tokens for prompt cache reads and writes, same source (Ergo-1.0 model card, Pricing).
# US CRIS: cache read $0.033, cache write (TTL 30 mins) $1.375. Global CRIS: $0.03 and $1.25.
CACHE_PRICES_PER_1M: Dict[str, Tuple[float, float]] = {
    "us.amazon.ergo-1.0": (0.033, 1.375),
    "global.amazon.ergo-1.0": (0.03, 1.25),
}


def estimate_cost(
    model_id: str,
    input_tokens: int,
    output_tokens: int,
    override: Optional[Tuple[float, float]] = None,
) -> Optional[float]:
    """Return the list price cost in USD, or None if the model has no known price."""
    price = override or PRICES_PER_1M.get(model_id)
    if price is None:
        return None
    price_in, price_out = price
    return (input_tokens * price_in + output_tokens * price_out) / 1_000_000


def estimate_cost_with_cache(
    model_id: str,
    uncached_input_tokens: int,
    cache_read_tokens: int,
    cache_write_tokens: int,
    output_tokens: int,
    override: Optional[Tuple[float, float]] = None,
) -> Optional[float]:
    """List price cost with separate rates for cache reads and cache writes.

    If a model has no documented cache price, cached tokens are counted at the input rate.
    """
    price = override or PRICES_PER_1M.get(model_id)
    if price is None:
        return None
    price_in, price_out = price
    read_price, write_price = CACHE_PRICES_PER_1M.get(model_id, (price_in, price_in))
    if override:
        read_price, write_price = price_in, price_in
    return (
        uncached_input_tokens * price_in
        + cache_read_tokens * read_price
        + cache_write_tokens * write_price
        + output_tokens * price_out
    ) / 1_000_000
