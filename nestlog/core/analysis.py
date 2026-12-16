"""LLM analysis of a house: what goes in, when it runs, what is stored."""

import io
import logging
import re

from django.conf import settings
from django.db.models import Max
from django.utils import timezone
from PIL import Image

from nestlog.core import documents as docs
from nestlog.core import facts, pricing
from nestlog.core.llm import AnalysisError, AnalysisInput, AnalystReply, AnthropicAnalyst
from nestlog.core.models import Analysis, House, SearchProfile
from nestlog.core.valuation import land_price_for

log = logging.getLogger(__name__)

MAX_PHOTOS = 40  # our photos first, then ✦ document images, then the listing
MAX_MAILS = 20
MAIL_CHARACTERS = 4000
WILLHABEN = "no-reply@willhaben.at"
# Where the quoted earlier message starts in a reply.
QUOTE_START = re.compile(
    r"^(?:(?:Am|On) .{4,120}(?:schrieb|wrote).*:\s*$|-{2,}\s*(?:Original|Urspr).*$|Von: .+$)",
    re.MULTILINE,
)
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
    reply = None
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
        analysis.address_found = _address_found(data.get("address"))
        analysis.facts_found = dict(data.get("facts") or {})
    except (AnalysisError, KeyError, TypeError) as error:
        log.warning("Analysis of %s failed: %r", house, error)
        analysis.state = Analysis.State.FAILED
        analysis.error = str(error) if isinstance(error, AnalysisError) else "Unexpected answer."
        if reply is None and isinstance(error, AnalysisError) and error.usage:
            reply = AnalystReply(data={}, model=error.model, usage=error.usage)
        if reply:  # the provider answered and billed, even though the answer is unusable
            _record_usage(analysis, reply)
        analysis.finished_at = timezone.now()
        analysis.save()
        return analysis
    _record_usage(analysis, reply)
    last = house.analyses.filter(state=Analysis.State.DONE).aggregate(v=Max("version"))["v"]
    analysis.version = (last or 0) + 1
    analysis.state = Analysis.State.DONE
    analysis.error = ""
    analysis.finished_at = timezone.now()
    analysis.save()
    facts.apply_found(house, analysis.facts_found, analysis.address_found)
    return analysis


def _address_found(answer) -> dict:
    if not isinstance(answer, dict) or not str(answer.get("address") or "").strip():
        return {}
    return {
        "address": str(answer["address"]).strip(),
        "found_in": str(answer.get("found_in") or "").strip(),
    }


DATE = re.compile(r"\d{2}\.\d{2}\.\d{4}")


def address_suggestion(house: House) -> dict | None:
    """The exact address the latest analysis that found one offers, unless already decided."""
    done = house.analyses.filter(state=Analysis.State.DONE).order_by("-version")
    found = next((a.address_found for a in done if a.address_found.get("address")), None)
    if not found:
        return None
    if _same(found["address"]) in (_same(house.address), _same(house.dismissed_address)):
        return None
    where = found["found_in"]
    if DATE.fullmatch(where):
        where = f"the mail of {where}"
    return {"address": found["address"], "where": where or "the mails"}


def _same(address: str) -> str:
    return " ".join(address.replace(",", " ").casefold().split())


def _record_usage(analysis: Analysis, reply: AnalystReply) -> None:
    analysis.model = reply.model
    analysis.input_tokens = reply.usage.get("input_tokens", 0)
    analysis.output_tokens = reply.usage.get("output_tokens", 0)
    analysis.cache_read_tokens = reply.usage.get("cache_read_input_tokens", 0)
    analysis.cache_write_tokens = reply.usage.get("cache_creation_input_tokens", 0)
    analysis.cost_usd = pricing.cost_usd(reply.model, reply.usage)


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

    auction = getattr(house, "auction", None)
    if auction:
        parts.append("## Court auction\n" + _lines(auction_lines(auction)))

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

    mails = analysable_mails(house)
    if mails:
        parts.append("## Mails (oldest first)\n\n" + "\n\n".join(_mail(m) for m in mails))

    plan = docs.reading_plan(house)
    read = [r for r in plan if r.read]
    pdfs = [(r.document.name, docs.pages(r.document, r.first, r.read)) for r in read if r.pages]
    starred_images = [_downscaled(r.document.file) for r in read if r.pages is None]
    if read:
        listed = "\n".join(f"- {r.summary}" for r in read)
        parts.append("## Documents (attached as files)\n" + listed)

    entries = list(house.entries.order_by("at", "id").prefetch_related("photos"))
    if entries:
        parts.append("## Our notes (oldest first)\n\n" + "\n\n".join(_entry(e) for e in entries))
    ours = [shot for entry in reversed(entries) for shot in entry.photos.all()][:MAX_PHOTOS]
    photos = [p for p in (_downscaled(shot.file) for shot in ours) if p]

    snapshot = house.listing_snapshot
    photos += [image for image in starred_images if image][: MAX_PHOTOS - len(photos)]
    if snapshot:
        listing_facts = _lines(sorted(snapshot.facts.items()))
        parts.append(
            f"## The listing as of {snapshot.taken_on:%d.%m.%Y}\n"
            f"Title: {snapshot.title}\n{listing_facts}\n\n{snapshot.description}"
        )
        listing_photos = snapshot.photos.all()[: max(0, MAX_PHOTOS - len(photos))]
        photos += [p for p in (_downscaled(photo.file) for photo in listing_photos) if p]

    not_read = [
        f"{r.document.name} ({r.note.removeprefix('not read: ')})" for r in plan if not r.read
    ]
    not_read = [n.replace("(the PDF cannot be opened)", "(cannot be read)") for n in not_read]
    not_read += [f"{d.name} (Other)" for d in docs.for_house(house) if not d.read_by_analysis]
    inputs = {
        "snapshot": f"{snapshot.taken_on:%d.%m.%Y}" if snapshot else None,
        "photos": len(photos),
        "criteria": bool(criteria),
        "notes": bool(house.notes),
        "prices": len(prices),
        "mails": len(mails),
        "newest_mail": f"{mails[-1].date:%d.%m.%Y}" if mails else None,
        "mail_ids": [m.pk for m in mails],
        "documents": [r.summary for r in read],
        "document_ids": [r.document.pk for r in plan],
        "not_read": not_read,
        "entry_ids": [e.pk for e in entries],
        "our_photos": len(ours),
    }
    analysis_input = AnalysisInput(text="\n\n".join(parts), images=photos, documents=pdfs)
    return analysis_input, inputs


def analysable_mails(house) -> list:
    """The house's mails for the analysis: newest 20, oldest first; willhaben's copies left out."""
    mails = house.mails.exclude(sender__icontains=WILLHABEN).order_by("-date", "-id")
    return list(reversed(mails[:MAX_MAILS]))


def _mail(mail) -> str:
    who = "sent by us" if mail.direction == mail.Direction.OUT else f"from {mail.sender}"
    text = QUOTE_START.split(mail.text, maxsplit=1)[0]
    text = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith(">"))
    text = text.strip()[:MAIL_CHARACTERS]
    return f"### {mail.date:%d.%m.%Y} ({who})\nSubject: {mail.subject}\n\n{text}"


def _entry(entry) -> str:
    who = entry.author.username if entry.author else "one of us"
    photos = f" ({entry.photos.count()} photos attached)" if entry.photos.all() else ""
    when = f"{timezone.localtime(entry.at):%d.%m.%Y %H:%M}"
    return f"### {when} · {entry.title} ({who}){photos}\n\n{entry.text}"


def auction_lines(auction) -> list[tuple[str, object]]:
    """What the edict says about a court auction, for the LLM."""

    def eur(value):
        return f"€ {value:,}".replace(",", ".") if value is not None else None

    when = timezone.localtime(auction.auction_at) if auction.auction_at else None
    return [
        ("Auction date", f"{when:%d.%m.%Y %H:%M}" if when else None),
        ("Court and case", f"{auction.court} {auction.case_number}"),
        ("Category", auction.category),
        ("Schätzwert (court valuation)", eur(auction.estimate)),
        ("Geringstes Gebot (lowest accepted bid)", eur(auction.minimum_bid)),
        ("Description from the edict", auction.description),
    ]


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
