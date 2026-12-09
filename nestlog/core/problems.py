"""What needs attention in the running app: the warnings Admin shows, in short, for the
top of Activity and the mark on its tab."""

from django.conf import settings

from nestlog.core import backup, health
from nestlog.core.models import LandPriceImport, MailboxState


def current() -> list[str]:
    found = []
    scheduler = health.scheduler()
    if scheduler is None:
        found.append("The scheduler has never run: no listing checks, mail or analyses.")
    elif scheduler.version != settings.NESTLOG_VERSION:
        found.append(
            f"The scheduler runs version {scheduler.version}, the web app "
            f"{settings.NESTLOG_VERSION}."
        )
    if backup.storage()["low"]:
        found.append("Little space left on the data volume.")
    if backup.status()["late"]:
        found.append("The nightly database snapshot is missing; your backup needs it.")
    mailbox = MailboxState.objects.first()
    if settings.IMAP_HOST and mailbox and mailbox.error:
        found.append(f"Mail: {mailbox.error}")
    land_prices = LandPriceImport.objects.exclude(error="").first()
    if land_prices:
        found.append(f"Land prices {land_prices.year}: {land_prices.error}")
    return found
