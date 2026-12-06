"""API prices in USD per million tokens, from Anthropic's price list (checked 2026-12-06).

Each analysis stores the cost at the time, so changing a price never rewrites history.
"""

from decimal import Decimal

PER_MILLION = {
    # model: (input, output)
    "claude-opus-5-5": (Decimal("4.00"), Decimal("20.00")),
    "claude-sonnet-5-5": (Decimal("2.00"), Decimal("10.00")),
    "claude-haiku-5-5": (Decimal("0.10"), Decimal("0.50")),  # prompts up to 100K tokens
}
# Prompt caching: writing costs 1.25x the input price, reading 0.1x.
CACHE_WRITE, CACHE_READ = Decimal("1.25"), Decimal("0.1")


def cost_usd(model: str, usage: dict) -> Decimal | None:
    """The cost of one request, or None for a model without a known price."""
    prices = PER_MILLION.get(model)
    if not prices:
        return None
    price_in, price_out = prices
    total = (
        usage.get("input_tokens", 0) * price_in
        + usage.get("output_tokens", 0) * price_out
        + usage.get("cache_creation_input_tokens", 0) * price_in * CACHE_WRITE
        + usage.get("cache_read_input_tokens", 0) * price_in * CACHE_READ
    ) / Decimal(1_000_000)
    return total.quantize(Decimal("0.0001"))
