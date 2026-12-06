"""Austrian number formats: € 549.000, 128,5 m², −1,2 %."""

from decimal import Decimal

from django import template

register = template.Library()


def _group(n: int) -> str:
    return f"{n:,}".replace(",", ".")


@register.filter
def eur(value):
    if value is None or value == "":
        return ""
    return f"€ {_group(round(value))}"


@register.filter
def num(value):
    """A decimal without trailing zeros: 128.50 → 128,5; 780.00 → 780."""
    if value is None or value == "":
        return ""
    d = Decimal(value).normalize()
    whole, _, frac = f"{d:f}".partition(".")
    out = _group(int(whole))
    return f"{out},{frac}" if frac else out


@register.filter
def pct(value):
    """A signed percentage with one decimal: −1,2 %, +3,0 %."""
    sign = "−" if value < 0 else "+"
    return f"{sign}{abs(value):.1f} %".replace(".", ",")


MODEL_NAMES = {
    "claude-opus-5-5": "Opus 5.5",
    "claude-sonnet-5-5": "Sonnet 5.5",
    "claude-haiku-5-5": "Haiku 5.5",
}


@register.filter
def model_name(model_id):
    return MODEL_NAMES.get(model_id, model_id)


@register.filter
def usd(value):
    """API costs in dollars, as Anthropic bills them: $0.22, $0.006."""
    if value in (None, ""):
        return "–"
    value = Decimal(value)
    return f"${value:.2f}" if value >= Decimal("0.1") or value == 0 else f"${value:.3f}"
