"""Standard, short-context text prices in USD per million tokens, checked 2026-12-17."""

from decimal import Decimal
import re

PRICING_DATE = "2026-12-17"
PRICING_SOURCE = "https://developers.openai.com/api/docs/pricing?latest-pricing=standard"
# Input, cached input, output. Never guess a price for an unlisted model.
RATES = {
    "gpt-6-luna": ("0.10", "0.01", "0.50"),
    "gpt-6.1-terra": ("1.00", "0.05", "5.00"),
    "gpt-6.2-sol": ("2.00", "0.10", "10.00"),
    "gpt-6.3-astra": ("8.00", "0.40", "40.00"),
}


def estimate_cost_usd(
    model: str, input_tokens: int | None, output_tokens: int | None,
    cached_input_tokens: int | None,
) -> float | None:
    model = re.sub(r"-\d{4}-\d{2}-\d{2}$", "", model)
    rates = RATES.get(model)
    if rates is None or input_tokens is None or output_tokens is None:
        return None
    cached = cached_input_tokens or 0
    if min(input_tokens, output_tokens, cached) < 0 or cached > input_tokens:
        return None
    regular_rate, cached_rate, output_rate = map(Decimal, rates)
    amount = ((input_tokens - cached) * regular_rate + cached * cached_rate + output_tokens * output_rate)
    return float(amount / Decimal(1_000_000))
