"""Slice 5b: which house a mail is about, and what that means for the house's status.

Tried in order; the first confident match wins (docs/design.md, "Matching a mail to a house"):
willhaben code or link → reply thread → listing title → known makler.
"""

import datetime as dt
import logging
from email import policy
from email.parser import BytesParser
from email.utils import getaddresses, parseaddr

from django.conf import settings
from django.db.models import Q
from django.utils import timezone

from nestlog.core import facts, intake
from nestlog.core.analysis import request_analysis
from nestlog.core.decisions import advance_automatically
from nestlog.core.models import Analysis, House, Mail

log = logging.getLogger(__name__)
Status = House.Status
DONE = [Status.REJECTED, Status.BOUGHT]
WILLHABEN = "no-reply@willhaben.at"


def match_waiting(now: dt.datetime) -> int:
    """Try every waiting mail, oldest first, so a thread's first mail is placed first."""
    placed = 0
    waiting = Mail.objects.filter(house=None, no_auto_match=False, discarded_at=None)
    waiting = waiting.order_by("date", "id")
    for mail in waiting:
        try:
            placed += bool(match(mail, now))
        except Exception:  # one odd mail must not stop the others
            log.exception("Matching mail %s failed", mail.pk)
    return placed


def match(mail: Mail, now: dt.datetime) -> House | None:
    found = intake.listing_in_mail(mail)
    if found:
        # Only a listing nestlog already follows. The inquiry address also gets willhaben's
        # newsletters and tips, so a new house is only ever made by hand, from the Inbox.
        house = intake.known_house(found[1])
        return assign(mail, house, Mail.Match.CODE) if house else None
    for how, rule in [
        (Mail.Match.REPLY, _by_reply),
        (Mail.Match.TITLE, _by_title),
        (Mail.Match.MAKLER, _by_makler),
    ]:
        house = rule(mail)
        if house:
            return assign(mail, house, how)
    return None


def assign(mail: Mail, house: House, how: str, user=None) -> House:
    """Put a mail on a house, and move the house on as its mails say (by nestlog)."""
    mail.house, mail.matched_by, mail.assigned_by = house, how, user
    mail.no_auto_match = False
    mail.save(update_fields=["house", "matched_by", "assigned_by", "no_auto_match"])
    _contact_from(mail, house)
    if house.status == Status.WATCHING:
        advance_automatically(house, Status.INQUIRED)
    if house.status == Status.INQUIRED and has_pdf(mail):
        advance_automatically(house, Status.DOCUMENTS_RECEIVED)
    now = timezone.now()
    if _recent(mail, now) and any(d.read_by_analysis for d in mail.documents.all()):
        request_analysis(house, Analysis.Trigger.AUTO, timezone.localdate(now))
    return house


def send_back(mail: Mail) -> None:
    """ "Not this house": back to the Inbox, for a person to assign."""
    mail.house, mail.matched_by, mail.assigned_by = None, "", None
    mail.no_auto_match = True
    mail.save(update_fields=["house", "matched_by", "assigned_by", "no_auto_match"])


def _recent(mail: Mail, now: dt.datetime) -> bool:
    return now - mail.date <= dt.timedelta(days=settings.MAIL_ANALYSIS_MAX_AGE_DAYS)


def _by_reply(mail: Mail) -> House | None:
    message = _message(mail)
    ids = " ".join(str(message[h] or "") for h in ("In-Reply-To", "References")).split()
    if not ids:
        return None
    earlier = Mail.objects.filter(message_id__in=ids).exclude(house=None).order_by("-date")
    return earlier.first().house if earlier.exists() else None


def _by_title(mail: Mail) -> House | None:
    subject = mail.subject.casefold()
    hits = [h for h in House.objects.exclude(status__in=DONE) if _title_in(h, subject)]
    return hits[0] if len(hits) == 1 else None


def _title_in(house: House, subject: str) -> bool:
    titles = {house.title}
    snapshot = house.listing_snapshot
    if snapshot and snapshot.title:
        titles.add(snapshot.title)
    for title in list(titles):
        head = title.split(" - ")[0]
        if head != title:
            titles.add(head)
    return any(len(t.strip()) >= 8 and t.strip().casefold() in subject for t in titles)


def _by_makler(mail: Mail) -> House | None:
    others = _counterparts(mail) - {WILLHABEN}
    if not others:
        return None
    query = Q()
    for address in others:
        query |= Q(sender__icontains=address) | Q(to__icontains=address)
    houses = {
        m.house
        for m in Mail.objects.filter(query).exclude(house=None).exclude(pk=mail.pk)
        if m.house.status not in DONE and others & _counterparts(m)
    }
    return houses.pop() if len(houses) == 1 else None


def _contact_from(mail: Mail, house: House) -> None:
    """A makler's mail names its sender: mail address, person, and "Person | Company"."""
    if mail.direction != Mail.Direction.IN or not (_counterparts(mail) - {WILLHABEN}):
        return
    name, address = parseaddr(mail.sender)
    person, _, company = (part.strip() for part in name.partition("|"))
    values = {"contact_email": address, "contact_person": person, "contact_company": company}
    when = f"{timezone.localtime(mail.date):%d.%m.%Y}" if mail.date else ""
    facts.fill_contact(house, values, facts.Source.MAIL, when)


def _counterparts(mail: Mail) -> set[str]:
    """The other side of a mail: the sender of a received one, the recipients of a sent one."""
    field = mail.to if mail.direction == Mail.Direction.OUT else mail.sender
    ours = {a.lower() for a in settings.INQUIRY_ADDRESSES}
    return {a.lower() for _, a in getaddresses([field]) if a and a.lower() not in ours}


def _message(mail: Mail):
    with mail.file.open("rb") as raw:
        return BytesParser(policy=policy.default).parse(raw)


def has_pdf(mail: Mail) -> bool:
    for part in _message(mail).walk():
        name = (part.get_filename() or "").lower()
        if part.get_content_type() == "application/pdf" or name.endswith(".pdf"):
            return True
    return False
