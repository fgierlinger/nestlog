"""Activity: what happened across all houses, newest first, and what is new to whom.

New to you is what someone else or nestlog did after you last opened Activity (for the
tab) or the house (for its dot in the list); what you did yourself never is.
Admin's warnings sit on top.
"""

import datetime as dt
from itertools import groupby

from django.utils import timezone

from nestlog.core import problems, timeline
from nestlog.core.models import ActivityRead, Auction, HouseVisit

SHOWN = 50


def events(group: str = "") -> list[timeline.Entry]:
    found = [*timeline.collect({}), *_dismissed_auctions()]
    found.sort(key=lambda e: (e.at, e.order), reverse=True)
    return [e for e in found if not e.routine and (not group or e.group == group)]


def _dismissed_auctions():
    """Auctions set aside: they have no house, so only Activity shows them."""
    dismissed = Auction.objects.filter(decision=Auction.Decision.DISMISS).select_related(
        "decided_by"
    )
    for auction in dismissed:
        yield timeline.Entry(
            kind="set_aside",
            group="decisions",
            at=auction.decided_at,
            recorded=auction.decided_at,
            title="Auction: not for us",
            who=auction.decided_by.username if auction.decided_by else "someone",
            item=auction,
            order=auction.pk,
            actor_id=auction.decided_by_id,
        )


def read_up_to(user) -> dt.datetime:
    """When the user last opened Activity; an account that never did starts now."""
    read, _ = ActivityRead.objects.get_or_create(user=user, defaults={"at": timezone.now()})
    return read.at


def is_new(event: timeline.Entry, user, since: dt.datetime) -> bool:
    return event.recorded > since and event.actor_id != user.pk


def unread(user) -> int:
    since = read_up_to(user)
    return sum(is_new(e, user, since) for e in events())


def new_per_house(user) -> dict[int, int]:
    """For each house: how much is new to the user since they last opened it."""
    visits = dict(HouseVisit.objects.filter(user=user).values_list("house_id", "at"))
    counts = {}
    for event in events():
        if event.house_id is None:
            continue
        opened = visits.get(event.house_id)
        if event.actor_id != user.pk and (opened is None or event.recorded > opened):
            counts[event.house_id] = counts.get(event.house_id, 0) + 1
    return counts


def opened(user, house) -> None:
    HouseVisit.objects.update_or_create(user=user, house=house, defaults={"at": timezone.now()})


def for_page(user, group: str = "", shown: int = SHOWN) -> dict:
    """The page, as of the user's last visit; the visit itself marks everything read."""
    group = group if group in timeline.GROUPS else ""
    since = read_up_to(user)
    found = events(group)
    rows = [(e, is_new(e, user, since)) for e in found[:shown]]
    ActivityRead.objects.filter(user=user).update(at=timezone.now())
    return {
        "days": [(_day(day), list(group_rows)) for day, group_rows in groupby(rows, _date)],
        "total": len(found),
        "shown": shown,
        "more": shown + SHOWN if len(found) > shown else None,
        "group": group,
        "groups": timeline.GROUPS,
        "problems": problems.current(),
    }


def _date(row) -> dt.date:
    return timezone.localtime(row[0].at).date()


def _day(day: dt.date) -> str:
    today = timezone.localdate()
    if day == today:
        return "Today"
    if day == today - dt.timedelta(days=1):
        return "Yesterday"
    return f"{day:%a %d.%m.}" + ("" if day.year == today.year else f"{day:%Y}")
