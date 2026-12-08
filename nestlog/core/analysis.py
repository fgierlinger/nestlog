"""LLM analysis of a house: what goes in, when it runs, what is stored."""

import io
import logging

from django.conf import settings
from django.db.models import Max
from django.utils import timezone
from PIL import Image

from nestlog.core import pricing
from nestlog.core.llm import AnalysisError, AnalysisInput, AnthropicAnalyst
from nestlog.core.models import Analysis, House, SearchProfile
from nestlog.core.valuation import land_price_for

log = logging.getLogger(__name__)

MAX_PHOTOS = 20
PHOTO_EDGE = 1024  # px, longest side; keeps image tokens (and cost) down
FACTS = [
    ("living_area", "Living area (m²)"),
    ("plot_area", "Plot (m²)"),
    ("rooms", "Rooms"),
    ("year_built", "Year built"),
    ("heating", "Heating"),
    ("hwb", "HWB (kWh/m²a)"),
]
CRITERIA = [
    ("max_price", "Maximum price (€)"),
    ("comfortable_price", "Comfortable price (€)"),
    ("financing", "Financing notes"),
    ("region", "Region"),
    ("commute", "Commute anchors"),
    ("must_haves", "Must-haves"),
    ("nice_to_haves", "Nice-to-haves"),
    ("deal_breakers", "Deal-breakers"),
]


def get_analyst():
    if settings.LLM_PROVIDER != "anthropic":
        raise AnalysisError(f"Unknown LLM provider {settings.LLM_PROVIDER!r}.")
    return AnthropicAnalyst(settings.LLM_API_KEY, settings.LLM_MODEL)


def analyses_enabled() -> bool:
    return bool(settings.LLM_API_KEY)


def analyse_house(house: House, analysis: Analysis | None = None) -> Analysis:
    """Run one analysis now and store it (as the next version when it succeeds)."""
    analysis = analysis or Analysis(house=house, trigger=Analysis.Trigger.MANUAL)
    analysis.state = Analysis.State.RUNNING
    analysis.save()
    analysis_input, inputs = collect_input(house)
    analysis.inputs = inputs
    analysis.criteria_as_of = SearchProfile.load().changed_at
    try:
        reply = get_analyst().analyse(analysis_input)
        data = reply.data
        analysis.summary = data["summary"]
        analysis.questions = list(data["questions_for_makler"])
        analysis.advice = list(data["advice"])
        analysis.verdict = data["verdict"]
        analysis.verdict_reason = data["verdict_reason"]
        analysis.verdict_explanation = data["verdict_explanation"]
        analysis.valuation = dict(data.get("valuation") or {})
    except (AnalysisError, KeyError, TypeError) as error:
        log.warning("Analysis of %s failed: %r", house, error)
        analysis.state = Analysis.State.FAILED
        analysis.error = str(error) if isinstance(error, AnalysisError) else "Unexpected answer."
        analysis.finished_at = timezone.now()
        analysis.save()
        return analysis
    analysis.model = reply.model
    analysis.input_tokens = reply.usage.get("input_tokens", 0)
    analysis.output_tokens = reply.usage.get("output_tokens", 0)
    analysis.cache_read_tokens = reply.usage.get("cache_read_input_tokens", 0)
    analysis.cache_write_tokens = reply.usage.get("cache_creation_input_tokens", 0)
    analysis.cost_usd = pricing.cost_usd(reply.model, reply.usage)
    last = house.analyses.filter(state=Analysis.State.DONE).aggregate(v=Max("version"))["v"]
    analysis.version = (last or 0) + 1
    analysis.state = Analysis.State.DONE
    analysis.error = ""
    analysis.finished_at = timezone.now()
    analysis.save()
    return analysis


def request_analysis(house: House, trigger: str, today, user=None) -> Analysis | None:
    """Queue an analysis, unless one is waiting already or an automatic one ran today."""
    if not analyses_enabled():
        return None
    waiting = house.analyses.filter(state__in=[Analysis.State.PENDING, Analysis.State.RUNNING])
    if waiting.exists():
        return None
    if trigger == Analysis.Trigger.AUTO:
        auto_today = house.analyses.filter(
            trigger=Analysis.Trigger.AUTO, requested_on=today
        ).exists()
        if auto_today:
            return None
    return house.analyses.create(trigger=trigger, requested_by=user, requested_on=today)


def run_pending_analyses() -> None:
    """Run every waiting analysis, oldest first. Called by the scheduler every minute."""
    for analysis in Analysis.objects.filter(state=Analysis.State.PENDING).order_by("id"):
        analyse_house(analysis.house, analysis)


def collect_input(house: House) -> tuple[AnalysisInput, dict]:
    parts = []
    profile = SearchProfile.load()
    criteria = [(label, getattr(profile, name)) for name, label in CRITERIA]
    criteria = [(label, value) for label, value in criteria if value not in (None, "")]
    if criteria:
        parts.append("## Search criteria\n" + _lines(criteria))

    facts = [(label, getattr(house, name)) for name, label in FACTS]
    ours = [("Title", house.title), ("Address", house.address), *facts]
    parts.append("## The house (entered or confirmed by the couple)\n" + _lines(ours))
    if house.notes:
        parts.append("## The couple's notes\n" + house.notes)

    prices = list(house.prices.order_by("date", "id"))
    if prices:
        rows = [f"- {p.date:%d.%m.%Y}: € {p.price} ({p.get_source_display()})" for p in prices]
        parts.append("## Price history (oldest first)\n" + "\n".join(rows))

    official = land_price_for(house)
    if official:
        parts.append(
            f"## Land price\nOfficial land price: {official.eur_per_m2} €/m² ({official.label}, "
            f"{official.source}). Use it: return land_price_eur_m2 null."
        )
    else:
        parts.append(
            "## Land price\nNo official land price is known for this location; "
            "propose land_price_eur_m2 with a reason."
        )

    snapshot = house.listing_snapshot
    photos = []
    if snapshot:
        listing_facts = _lines(sorted(snapshot.facts.items()))
        parts.append(
            f"## The listing as of {snapshot.taken_on:%d.%m.%Y}\n"
            f"Title: {snapshot.title}\n{listing_facts}\n\n{snapshot.description}"
        )
        photos = [_downscaled(photo.file) for photo in snapshot.photos.all()[:MAX_PHOTOS]]
        photos = [photo for photo in photos if photo]

    inputs = {
        "snapshot": f"{snapshot.taken_on:%d.%m.%Y}" if snapshot else None,
        "photos": len(photos),
        "criteria": bool(criteria),
        "notes": bool(house.notes),
        "prices": len(prices),
    }
    return AnalysisInput(text="\n\n".join(parts), images=photos), inputs


def _lines(pairs) -> str:
    return "\n".join(f"- {label}: {value}" for label, value in pairs if value not in (None, ""))


def _downscaled(file) -> bytes | None:
    try:
        with file.open("rb") as source:
            image = Image.open(source)
            image.thumbnail((PHOTO_EDGE, PHOTO_EDGE))
            out = io.BytesIO()
            image.convert("RGB").save(out, "JPEG", quality=80)
            return out.getvalue()
    except (OSError, ValueError) as error:
        log.warning("Photo %s skipped: %s", file.name, error)
        return None
