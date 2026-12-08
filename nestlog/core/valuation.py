"""Simplified Sachwert: land value + building value, shown as a range.

land value     = plot area × land price
building value = living area × construction cost (new build, €/m²) × condition factor
estimate       = land value + building value, range ±8 %
"""

import re
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from nestlog.core.land_prices import SOURCE
from nestlog.core.models import Analysis, LandPrice, ValuationOverride

RANGE = Decimal("0.08")


@dataclass
class Estimate:
    land_value: int | None = None
    building_value: int | None = None
    value: int | None = None
    low: int | None = None
    high: int | None = None
    missing: list[str] = field(default_factory=list)

    def difference(self, asking_price) -> Decimal | None:
        """How far the asking price is above (+) or below (−) the estimate, in %."""
        if not asking_price or not self.value:
            return None
        percent = (Decimal(asking_price) - self.value) / self.value * 100
        return percent.quantize(Decimal("0.1"), ROUND_HALF_UP)


def _euros(amount: Decimal) -> int:
    return int(amount.quantize(Decimal("1"), ROUND_HALF_UP))


def estimate(plot_area, living_area, land_price, construction_cost, condition_factor) -> Estimate:
    inputs = {
        "plot area": plot_area,
        "living area": living_area,
        "land price": land_price,
        "construction cost": construction_cost,
        "condition factor": condition_factor,
    }
    missing = [name for name, value in inputs.items() if value is None]
    if missing:
        return Estimate(missing=missing)
    land = Decimal(plot_area) * Decimal(land_price)
    building = Decimal(living_area) * Decimal(construction_cost) * Decimal(condition_factor)
    total = land + building
    return Estimate(
        land_value=_euros(land),
        building_value=_euros(building),
        value=_euros(total),
        low=_euros(total * (1 - RANGE)),
        high=_euros(total * (1 + RANGE)),
    )


@dataclass(frozen=True)
class OfficialPrice:
    eur_per_m2: Decimal
    label: str
    source: str


def land_price_for(house) -> OfficialPrice | None:
    """The Statistik Austria price for where the house is, or None."""
    row = None
    if house.municipality_code:
        row = LandPrice.objects.filter(municipality_code=house.municipality_code).first()
    listing = house.listings.exclude(municipality="").first()
    if not row and listing:
        row = _match(listing)
    if not row:
        return None
    label = row.municipality or f"district average {row.district}"
    return OfficialPrice(row.eur_per_m2, label, SOURCE.format(year=row.year))


def _match(listing) -> LandPrice | None:
    prices = LandPrice.objects.filter(province=listing.province) if listing.province else None
    if not prices:
        prices = LandPrice.objects.all()
    if listing.province == "Wien" or re.fullmatch(r"1\d\d0", listing.post_code or ""):
        number = (listing.post_code or "")[1:3]
        return prices.filter(district_code=f"9{number}", municipality_code="").first()
    name = _norm(listing.municipality)
    district = _norm(listing.district)
    candidates = [p for p in prices.exclude(municipality="") if _norm(p.municipality) == name]
    if len(candidates) > 1:
        candidates = [p for p in candidates if _norm(p.district) == district] or candidates
    if candidates:
        return candidates[0]
    return next(
        (p for p in prices.filter(municipality_code="") if _norm(p.district) == district), None
    )


def _norm(name: str) -> str:
    name = re.sub(r"\(.*?\)", "", name or "").casefold()
    name = re.sub(r"\bst\.\s*", "sankt ", name)
    return re.sub(r"[\s\-]+", " ", name).strip()


@dataclass
class Assumption:
    key: str
    value: Decimal | None
    reason: str = ""
    override: ValuationOverride | None = None

    @property
    def text(self) -> str:
        """The value as typed into the form: 346.2, 2900, 0.6."""
        if self.value is None:
            return ""
        value = Decimal(self.value)
        return str(int(value)) if value == value.to_integral_value() else str(value.normalize())


def _decimal(value) -> Decimal | None:
    return None if value is None else Decimal(str(value))


def _proposed(value, at_most=None) -> Decimal | None:
    """A number the LLM proposed, or None when it cannot be right (0, negative, too big)."""
    value = _decimal(value)
    if value is None or value <= 0 or (at_most is not None and value > at_most):
        return None
    return value


# The model sometimes keeps writing the answer's JSON inside a text: '…","key":2500}'.
LEAKED_SYNTAX = re.compile(r'"\s*,\s*"\w+"\s*:.*\Z', re.DOTALL)


def _reason(text) -> str:
    return LEAKED_SYNTAX.sub("", text or "").strip()


def valuation_for(house) -> dict:
    """Everything the "Estimated value" panel shows: assumptions, estimate, range."""
    done = house.analyses.filter(state=Analysis.State.DONE).first()
    proposed = done.valuation if done else {}
    official = land_price_for(house)
    overrides = {}
    for o in house.valuation_overrides.select_related("user"):
        overrides.setdefault(o.key, o)

    if official:
        land = Assumption("land_price", official.eur_per_m2, f"{official.source}: {official.label}")
    else:
        land = Assumption(
            "land_price",
            _proposed(proposed.get("land_price_eur_m2")),
            _reason(proposed.get("land_price_reason")),
        )
    cost = Assumption(
        "construction_cost",
        _proposed(proposed.get("construction_cost_eur_m2")),
        _reason(proposed.get("construction_cost_reason")),
    )
    factor = Assumption(
        "condition_factor",
        _proposed(proposed.get("condition_factor"), at_most=1),
        _reason(proposed.get("condition_factor_reason")),
    )
    for assumption in (land, cost, factor):
        o = overrides.get(assumption.key)
        if o and o.value is not None:
            assumption.value, assumption.override = o.value, o

    result = estimate(house.plot_area, house.living_area, land.value, cost.value, factor.value)
    asking = house.current_price
    context = {"land": land, "cost": cost, "factor": factor, "estimate": result, "asking": asking}
    if result.value:
        context["difference"] = result.difference(asking)
        if asking:
            lo, hi = (
                min(result.low, asking) * Decimal("0.95"),
                max(result.high, asking) * Decimal("1.05"),
            )
            position = lambda n: float((Decimal(n) - lo) / (hi - lo) * 100)  # noqa: E731
            ask = round(position(asking), 1)
            context["bar"] = {
                "left": round(position(result.low), 1),
                "right": round(100 - position(result.high), 1),
                "ask": ask,
                # Near an edge the label hangs inwards so it stays inside the box.
                "align": "start" if ask < 25 else "end" if ask > 75 else "",
                "min": _euros(lo),
                "max": _euros(hi),
            }
    return context


def parse_override(key: str, text: str) -> Decimal | None:
    """The value typed into the panel; ValueError with a message for the user."""
    if key not in ValuationOverride.Key.values:
        raise ValueError("Unknown value.")
    text = text.strip().replace(" ", "").replace(",", ".")
    if not text:
        return None
    try:
        value = Decimal(text)
    except ArithmeticError:
        raise ValueError("Enter a number.") from None
    if not value.is_finite() or value < 0:
        raise ValueError("Enter a number.")
    if key == "condition_factor" and value > 1:
        raise ValueError("The condition factor must be between 0 and 1.")
    return value
