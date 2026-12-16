"""A house's history in one list, newest first: mails, status changes, votes, prices,
analyses, the listing going offline, and the calls, viewings and notes the couple logged.
Activity shows the same for all houses.
"""

import datetime as dt
from dataclasses import dataclass, field
from email.utils import getaddresses

from django.utils import timezone

from nestlog.core.models import (
    Analysis,
    AuctionNews,
    House,
    Listing,
    Mail,
    PricePoint,
    StatusChange,
    Vote,
)
from nestlog.core.models import Entry as Logged

GROUPS = {
    "mail": "Mail",
    "notes": "Notes",
    "decisions": "Decisions",
    "price": "Price",
}
SHOWN = 30
VERDICTS = {"+": "fits", "~": "mixed", "-": "does not fit"}


@dataclass
class Entry:
    kind: str  # mail, status, vote, price, entry, added, analysis, offline, auction, set_aside
    group: str  # a key of GROUPS
    at: dt.datetime
    title: str
    who: str = ""
    body: str = ""
    item: object = None
    order: int = field(default=0)  # ties: later-created first
    house: House | None = None
    house_id: int | None = None
    # For Activity: when nestlog learned of it, and the account that did it (None: not one
    # of you, such as the makler or nestlog itself).
    recorded: dt.datetime | None = None
    actor_id: int | None = None
    routine: bool = False  # a price confirmed unchanged: left out of Activity


def entries(house: House) -> list[Entry]:
    return collect({"house": house})


def collect(scope: dict) -> list[Entry]:
    """Everything that happened to the houses in scope ({"house": h}, or {} for all)."""
    if "house" in scope:
        houses = {scope["house"].pk: scope["house"]}
    else:
        houses = {h.pk: h for h in House.objects.select_related("created_by")}
    found = [
        *_added(houses),
        *_mails(scope),
        *_status_changes(scope),
        *_votes(scope),
        *_prices(scope),
        *_entries(scope),
        *_analyses(scope),
        *_offline(scope),
        *_auction_news(scope),
    ]
    for entry in found:
        entry.house = houses.get(entry.house_id)
        entry.recorded = entry.recorded or entry.at
    return sorted(found, key=lambda e: (e.at, e.order), reverse=True)


def for_page(house: House, group: str = "", show_all: bool = False) -> dict:
    """What the Timeline panel shows: the chosen group, the newest 30 unless all."""
    group = group if group in GROUPS else ""
    chosen = [e for e in entries(house) if not group or e.group == group]
    return {
        "timeline": chosen if show_all else chosen[:SHOWN],
        "timeline_total": len(chosen),
        "timeline_group": group,
        "timeline_groups": GROUPS,
    }


def _event(source, **fields) -> Entry:
    return Entry(order=source.pk, house_id=source.house_id, **fields)


def _added(houses):
    for house in houses.values():
        title = "House added"
        if house.origin in (House.Origin.WILLHABEN, House.Origin.MAIL, House.Origin.AUCTION):
            title += f" {house.get_origin_display()}"
        yield Entry(
            kind="added",
            group="decisions",
            at=house.created_at,
            title=title,
            who=_name(house.created_by) if house.created_by_id else _nestlog(house),
            house_id=house.pk,
            actor_id=house.created_by_id,
        )


def _nestlog(house) -> str:
    # Before 0.23 nobody recorded who added a house.
    return "nestlog" if house.origin else ""


def _name(user) -> str:
    return user.username if user else "someone"


def _mails(scope):
    mails = Mail.objects.filter(house__isnull=False, **scope).prefetch_related("documents")
    for mail in mails:
        yield _event(
            mail,
            kind="mail",
            group="mail",
            at=mail.date or mail.fetched_at,
            recorded=mail.fetched_at,
            title=mail.subject or "(no subject)",
            who=_counterpart(mail),
            item=mail,
        )


def _counterpart(mail: Mail) -> str:
    """The sender's name, or whom we wrote to."""
    if mail.direction == Mail.Direction.OUT:
        names = [name or address for name, address in getaddresses([mail.to])]
        return "to " + ", ".join(names) if names else "sent"
    (name, address), *_ = getaddresses([mail.sender]) or [("", "")]
    return (name.split("|")[0].strip() or address) if (name or address) else mail.sender


def _status_changes(scope):
    for change in StatusChange.objects.filter(**scope).select_related("user"):
        yield _event(
            change,
            kind="status",
            group="decisions",
            at=change.at,
            title=f"{change.get_from_status_display()} → {change.get_to_status_display()}",
            who=change.user.username if change.user else "nestlog",
            body=change.note,
            actor_id=change.user_id,
        )


def _votes(scope):
    for vote in Vote.objects.filter(**scope).select_related("user"):
        yield _event(
            vote,
            kind="vote",
            group="decisions",
            at=vote.at,
            title=f"{vote.user.username} voted {vote.get_value_display()}",
            who=f"while {vote.get_status_display()}",
            body=vote.reason,
            actor_id=vote.user_id,
        )


def _entries(scope):
    logged = Logged.objects.filter(**scope).select_related("author", "edited_by")
    for entry in logged.prefetch_related("photos"):
        who = _name(entry.author)
        if entry.edited_by:
            who += f" · edited by {entry.edited_by.username}"
        yield _event(
            entry,
            kind="entry",
            group="notes",
            at=entry.at,
            recorded=entry.created_at,
            title=entry.title,
            who=who,
            body=entry.text,
            item=entry,
            actor_id=entry.author_id,
        )


def _prices(scope):
    points = PricePoint.objects.filter(**scope).order_by("house_id", "date", "id")
    previous = None
    for point in points:
        if previous is None or previous.house_id != point.house_id:
            title = f"Price {_eur(point.price)}"
        elif point.price < previous.price:
            title = f"Price lowered {_eur(previous.price)} → {_eur(point.price)}"
        elif point.price > previous.price:
            title = f"Price raised {_eur(previous.price)} → {_eur(point.price)}"
        else:
            title = f"Price confirmed {_eur(point.price)}"
        yield _event(
            point,
            kind="price",
            group="price",
            at=_noon(point.date),
            recorded=point.created_at,
            title=title,
            who=PricePoint.Source(point.source).label,
            routine=title.startswith("Price confirmed"),
        )
        previous = point


def _analyses(scope):
    finished = Analysis.objects.filter(
        state__in=[Analysis.State.DONE, Analysis.State.FAILED], finished_at__isnull=False, **scope
    ).select_related("requested_by")
    for analysis in finished:
        if analysis.state == Analysis.State.DONE:
            verdict = VERDICTS.get(analysis.verdict, "")
            title = f"Analysis v{analysis.version}" + (f": {verdict}" if verdict else "")
            body = analysis.verdict_reason
        else:
            title, body = "Analysis failed", analysis.error
        yield _event(
            analysis,
            kind="analysis",
            group="decisions",
            at=analysis.finished_at,
            title=title,
            who=analysis.requested_by.username if analysis.requested_by else "nestlog",
            body=body,
        )


def _offline(scope):
    for listing in Listing.objects.filter(offline_since__isnull=False, **scope):
        yield _event(
            listing,
            kind="offline",
            group="price",
            at=listing.offline_noticed_at or _noon(listing.offline_since),
            title="Listing offline",
            who=str(listing) if not listing.willhaben_id else "willhaben",
        )


def _auction_news(scope):
    query = {"auction__house": scope["house"]} if "house" in scope else {}
    news = AuctionNews.objects.filter(auction__house__isnull=False, **query)
    for item in news.select_related("auction"):
        if item.kind == AuctionNews.Kind.MOVED:
            when = timezone.localtime(item.auction_at)
            title = f"Auction moved to {when:%d.%m.%Y %H:%M}"
        elif item.kind == AuctionNews.Kind.SOLD:
            title = "Auction: sold" + (f" for {_eur(item.sale_price)}" if item.sale_price else "")
        elif item.kind == AuctionNews.Kind.CALLED_OFF:
            title = "Auction called off"
        elif item.kind == AuctionNews.Kind.CORRECTED:
            title = "Edict corrected"
        else:
            title = "Auction no longer listed"
        yield Entry(
            kind="auction",
            group="price",
            at=item.at,
            title=title,
            who="Ediktsdatei",
            item=item,
            order=item.pk,
            house_id=item.auction.house_id,
        )


def _noon(day: dt.date) -> dt.datetime:
    # A price has only a date; noon keeps it in its day in any time zone.
    return timezone.make_aware(dt.datetime.combine(day, dt.time(12)))


def _eur(amount: int) -> str:
    return "€ " + f"{amount:,}".replace(",", ".")
