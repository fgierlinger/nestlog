"""Inbox suggestions: a small model names the likely house for each mail left unmatched.

Asked once per mail, never applied by itself; the Inbox shows "Suggestion: X · Assign".
"""

import logging

from django.conf import settings

from nestlog.core import pricing
from nestlog.core.llm import AnalysisError, AnthropicSuggester
from nestlog.core.models import House, Mail, MailSuggestion

log = logging.getLogger(__name__)

PER_ROUND = 10  # mails asked about per scheduler tick
MAIL_CHARACTERS = 3000


def get_suggester():
    return AnthropicSuggester(settings.LLM_API_KEY, settings.LLM_SUGGEST_MODEL)


def suggest_waiting() -> None:
    if not settings.LLM_API_KEY:
        return
    houses = list(
        House.objects.exclude(status__in=[House.Status.REJECTED, House.Status.BOUGHT])
        .prefetch_related("listings")
        .order_by("title")
    )
    if not houses:
        return
    mails = Mail.objects.filter(house=None, suggestion=None).order_by("date")[:PER_ROUND]
    for mail in mails:
        suggest(mail, houses)


def suggest(mail: Mail, houses: list[House]) -> MailSuggestion:
    suggestion = MailSuggestion(mail=mail)
    try:
        reply = get_suggester().suggest(prompt(mail, houses))
    except AnalysisError as error:
        log.warning("Suggestion for mail %s failed: %s", mail.pk, error)
        suggestion.error = str(error)
        if error.usage:
            _record_usage(suggestion, error.model, error.usage)
    else:
        known = {house.pk: house for house in houses}
        suggestion.house = known.get(reply.data.get("house_id"))
        suggestion.reason = str(reply.data.get("reason") or "")[:300]
        _record_usage(suggestion, reply.model, reply.usage)
    suggestion.save()
    return suggestion


def _record_usage(suggestion, model, usage):
    suggestion.model = model
    suggestion.input_tokens = usage.get("input_tokens", 0)
    suggestion.output_tokens = usage.get("output_tokens", 0)
    suggestion.cost_usd = pricing.cost_usd(model, usage)


def prompt(mail: Mail, houses: list[House]) -> str:
    attachments = ", ".join(d.name for d in mail.documents.all()) or "none"
    lines = [
        "## The mail",
        f"Subject: {mail.subject}",
        f"From: {mail.sender}",
        f"Date: {mail.date:%d.%m.%Y}",
        f"Attachments: {attachments}",
        "",
        mail.text[:MAIL_CHARACTERS],
        "",
        "## The houses (number: title · address · place)",
        *(_house_line(house) for house in houses),
    ]
    return "\n".join(lines)


def _house_line(house: House) -> str:
    places = {
        f"{listing.post_code} {listing.municipality}".strip()
        for listing in house.listings.all()
        if listing.municipality or listing.post_code
    }
    parts = [house.title, house.address, *sorted(places)]
    return f"{house.pk}: " + " · ".join(part for part in parts if part)
