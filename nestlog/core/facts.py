"""Where key facts, the address and the price come from, and who may change them.

Who wins: your value (Edit) > the listing > the analysis. The analysis fills empty
fields and updates what an earlier analysis filled; it replaces an address only when the
current one is the listing's approximate one. The makler's contact also comes from the
makler's mails, ranked between the listing and the analysis.
"""

import re
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.utils import timezone

from nestlog.core.models import Document, FactSource, House, PricePoint

Source = FactSource.Source

# House field -> (key in the analysis answer, smallest, largest, decimal places)
FACTS = {
    "living_area": ("living_area_m2", Decimal("1"), Decimal("99999"), 2),
    "plot_area": ("plot_area_m2", Decimal("1"), Decimal("999999"), 2),
    "rooms": ("rooms", Decimal("1"), Decimal("99"), 1),
    "year_built": ("year_built", Decimal("1800"), Decimal("2100"), 0),
    "hwb": ("hwb", Decimal("0"), Decimal("9999"), 1),
}
CONTACT = ["contact_company", "contact_person", "contact_phone", "contact_email"]
TRACKED = [*FACTS, "heating", "address", "price", *CONTACT]
RANK = {Source.ANALYSIS: 1, Source.MAIL: 2, Source.LISTING: 3, Source.USER: 4}
DATE = re.compile(r"\d{2}\.\d{2}\.\d{4}")


def sources(house: House) -> dict[str, FactSource]:
    return {s.field: s for s in house.fact_sources.select_related("user")}


def record(house: House, field: str, source: str, found_in: str = "", user=None) -> None:
    FactSource.objects.update_or_create(
        house=house,
        field=field,
        defaults={"source": source, "found_in": found_in[:300], "user": user},
    )


def set_by_user(house: House, fields, user) -> None:
    """Fields saved in a form: yours from now on; a cleared field has no source again."""
    for field in fields:
        if field not in TRACKED or field == "price":  # a typed price is in the history
            continue
        if getattr(house, field) in (None, ""):
            house.fact_sources.filter(field=field).delete()
        else:
            record(house, field, Source.USER, user=user)


def fill_contact(house: House, values: dict, source: str, found_in: str = "") -> None:
    """Contact fields from a source: empty ones, and those a lower or equal source set."""
    known = sources(house)
    changed = []
    for field, value in values.items():
        value = " ".join(str(value or "").split())[: House._meta.get_field(field).max_length]
        if not value or getattr(house, field) == value:
            continue
        if field == "contact_email" and not _is_email(value):
            continue
        if getattr(house, field):
            current = known.get(field)
            if current is None or RANK[current.source] > RANK[source]:
                continue
        setattr(house, field, value)
        changed.append(field)
    if changed:
        house.save(update_fields=changed)
        for field in changed:
            record(house, field, source, found_in)


def _is_email(value: str) -> bool:
    try:
        validate_email(value)
    except ValidationError:
        return False
    return True


def apply_found(house: House, found: dict, address: dict) -> None:
    """Fill what the analysis found, where the rules allow it."""
    house.refresh_from_db()  # an edit may have happened while the analysis ran
    known = sources(house)

    def may_set(field):
        current = getattr(house, field)
        if current in (None, ""):
            return True
        source = known.get(field)
        return source is not None and source.source == Source.ANALYSIS

    changed = []
    for field, (key, low, high, places) in FACTS.items():
        answer = found.get(key) or {}
        value = _number(answer.get("value"), low, high, places)
        if value is None or not may_set(field) or getattr(house, field) == value:
            continue
        setattr(house, field, int(value) if field == "year_built" else value)
        changed.append((field, answer.get("found_in") or ""))
    heating = found.get("heating") or {}
    text = str(heating.get("value") or "").strip()[:200]
    if text and may_set("heating") and house.heating != text:
        house.heating = text
        changed.append(("heating", heating.get("found_in") or ""))

    exact = (address or {}).get("address", "").strip()[:300]
    if exact and exact != house.address and _address_replaceable(house, known.get("address")):
        house.address = exact
        house.address_precision = House.Precision.EXACT
        changed.append(("address", address.get("found_in") or ""))
    if changed:
        fields = [field for field, _ in changed]
        if "address" in fields:
            fields.append("address_precision")
        house.save(update_fields=fields)
        for field, found_in in changed:
            record(house, field, Source.ANALYSIS, found_in)

    price = found.get("asking_price_eur") or {}
    amount = _number(price.get("value"), Decimal("1000"), Decimal("99999999"), 0)
    if amount is not None and not house.prices.exists():
        house.prices.create(
            date=timezone.localdate(), price=int(amount), source=PricePoint.Source.DOCUMENT
        )
        record(house, "price", Source.ANALYSIS, price.get("found_in") or "")

    for field in CONTACT:
        answer = found.get(field) or {}
        fill_contact(
            house, {field: answer.get("value")}, Source.ANALYSIS, answer.get("found_in") or ""
        )


def _address_replaceable(house, source) -> bool:
    if not house.address:
        return True
    if source is not None:
        return source.source in (Source.LISTING, Source.ANALYSIS)
    return house.address_precision == House.Precision.APPROXIMATE  # from before sources


def _number(value, low, high, places) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        return None
    if not number.is_finite() or not low <= number <= high:
        return None
    return number.quantize(Decimal(1).scaleb(-places))


def hints(house: House) -> dict[str, dict]:
    """For each field with a known source: the short hint and its longer title."""
    names = {d.name: d for d in Document.objects.filter(house=house)}
    names.update({d.name: d for d in Document.objects.filter(mail__house=house)})
    result = {}
    for field, source in sources(house).items():
        if source.source == Source.USER:
            who = source.user.username if source.user else "someone"
            result[field] = {
                "text": f"set by {who}, {timezone.localtime(source.at):%d.%m.%Y}",
                "title": "Entered by hand; the analysis leaves it alone",
            }
        elif source.source == Source.MAIL:
            result[field] = {
                "text": f"from the mail of {source.found_in}",
                "title": "From the makler's mail",
            }
        elif source.source == Source.ANALYSIS:
            where = _where(source.found_in, names)
            result[field] = {
                "text": f"✦ from {where}",
                "title": f"recognized automatically in {source.found_in or 'the analysis'}",
            }
    latest = house.prices.first()
    if latest is None or latest.source != PricePoint.Source.DOCUMENT:
        result.pop("price", None)  # a newer price from elsewhere is the asking price now
    return result


KIND_NAMES = {
    Document.Kind.EXPOSE: "the exposé",
    Document.Kind.FLOOR_PLAN: "the floor plan",
    Document.Kind.ENERGY_CERTIFICATE: "the energy certificate",
}


def _where(found_in: str, documents: dict) -> str:
    if not found_in:
        return "the analysis"
    if DATE.fullmatch(found_in):
        return f"the mail of {found_in}"
    if found_in.casefold() == "listing":
        return "the listing"
    document = documents.get(found_in)
    if document and document.kind in KIND_NAMES:
        return KIND_NAMES[document.kind]
    return found_in
