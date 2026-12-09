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
