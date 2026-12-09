"""A house's history in one list, newest first: mails, status changes, votes, prices, and
the calls, viewings and notes the couple logged. The activity feed will reuse it.
"""

import datetime as dt
from dataclasses import dataclass, field
from email.utils import getaddresses

from django.utils import timezone

from nestlog.core.models import House, Mail, PricePoint

GROUPS = {
    "mail": "Mail",
    "notes": "Notes",
    "decisions": "Decisions",
    "price": "Price",
}
SHOWN = 30


@dataclass
class Entry:
    kind: str  # mail, status, vote, price, entry
    group: str  # a key of GROUPS
    at: dt.datetime
    title: str
    who: str = ""
    body: str = ""
    item: object = None
    order: int = field(default=0)  # ties: later-created first


def entries(house: House) -> list[Entry]:
    found = [
        *_mails(house),
        *_status_changes(house),
        *_votes(house),
        *_prices(house),
        *_entries(house),
    ]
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


def _mails(house):
    for mail in house.mails.prefetch_related("documents"):
        yield Entry(
            kind="mail",
            group="mail",
            at=mail.date or mail.fetched_at,
            title=mail.subject or "(no subject)",
            who=_counterpart(mail),
            item=mail,
            order=mail.pk,
        )


def _counterpart(mail: Mail) -> str:
    """The sender's name, or whom we wrote to."""
    if mail.direction == Mail.Direction.OUT:
        names = [name or address for name, address in getaddresses([mail.to])]
        return "to " + ", ".join(names) if names else "sent"
    (name, address), *_ = getaddresses([mail.sender]) or [("", "")]
    return (name.split("|")[0].strip() or address) if (name or address) else mail.sender


def _status_changes(house):
    for change in house.status_changes.select_related("user"):
        yield Entry(
            kind="status",
            group="decisions",
            at=change.at,
            title=f"{change.get_from_status_display()} → {change.get_to_status_display()}",
            who=change.user.username if change.user else "nestlog",
            body=change.note,
            order=change.pk,
        )


def _votes(house):
    for vote in house.votes.select_related("user"):
        yield Entry(
            kind="vote",
            group="decisions",
            at=vote.at,
            title=f"{vote.user.username} voted {vote.get_value_display()}",
            who=f"while {vote.get_status_display()}",
            body=vote.reason,
            order=vote.pk,
        )


def _entries(house):
    for entry in house.entries.select_related("author", "edited_by").prefetch_related("photos"):
        who = entry.author.username if entry.author else "someone"
        if entry.edited_by:
            who += f" · edited by {entry.edited_by.username}"
        yield Entry(
            kind="entry",
            group="notes",
            at=entry.at,
            title=entry.title,
            who=who,
            body=entry.text,
            item=entry,
            order=entry.pk,
        )


def _prices(house):
    points = list(house.prices.order_by("date", "id"))
    previous = None
    for point in points:
        if previous is None:
            title = f"Price {_eur(point.price)}"
        elif point.price < previous.price:
            title = f"Price lowered {_eur(previous.price)} → {_eur(point.price)}"
        elif point.price > previous.price:
            title = f"Price raised {_eur(previous.price)} → {_eur(point.price)}"
        else:
            title = f"Price confirmed {_eur(point.price)}"
        yield Entry(
            kind="price",
            group="price",
            at=_noon(point.date),
            title=title,
            who=PricePoint.Source(point.source).label,
            order=point.pk,
        )
        previous = point


def _noon(day: dt.date) -> dt.datetime:
    # A price has only a date; noon keeps it in its day in any time zone.
    return timezone.make_aware(dt.datetime.combine(day, dt.time(12)))


def _eur(amount: int) -> str:
    return "€ " + f"{amount:,}".replace(",", ".")
