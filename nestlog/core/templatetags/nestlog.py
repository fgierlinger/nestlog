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
