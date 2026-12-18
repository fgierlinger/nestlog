"""Austrian number formats: € 549.000, 128,5 m², −1,2 %."""

import datetime as dt
from decimal import Decimal
from urllib.parse import urlsplit

from django import template
from django.utils import timezone
from django.utils.timesince import timesince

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
    """API costs in dollars, to the cent or a tenth of one: $0,22, $0,006, $1.234,50."""
    if value in (None, ""):
        return "–"
    value = Decimal(value)
    places = 2 if value >= Decimal("0.1") or value == 0 else 3
    whole, _, frac = f"{value:.{places}f}".partition(".")
    return f"${_group(int(whole))},{frac}"


@register.filter
def usd0(value):
    """Like usd, but nothing counts as $0.00 (sums over no or failed analyses)."""
    return usd(value or 0)


@register.filter
def ago(moment):
    """ "just now" for the last minute, else "12 minutes ago"."""
    if timezone.now() - moment < dt.timedelta(minutes=1):
        return "just now"
    return f"{timesince(moment)} ago"


@register.filter
def filesize(size) -> str:
    """26 KB, 4,2 MB, 20,0 GB: whole kilobytes, larger sizes with one decimal comma."""
    if size is None:
        return ""
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{round(size / 1024)} KB"
    if size < 1024**3:
        return f"{size / 1024**2:.1f} MB".replace(".", ",")
    return f"{size / 1024**3:.1f} GB".replace(".", ",")


@register.filter
def get_item(mapping, key):
    return mapping.get(key) if mapping else None


@register.filter
def tel(number):
    """A phone number for a tel: link: digits and a leading +, nothing else."""
    number = str(number or "").strip()
    digits = "".join(c for c in number if c.isdigit())
    return f"+{digits}" if number.startswith("+") else digits


@register.filter
def site(url):
    """The site a link leads to: "https://www.willhaben.at/iad/…" → "www.willhaben.at"."""
    return urlsplit(str(url or "")).hostname or ""
