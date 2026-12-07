"""Is the scheduler alive, and does it run the same version as the web app?"""

import datetime as dt

from django.conf import settings
from django.utils import timezone

from nestlog.core.models import Heartbeat

# The scheduler beats every minute; this long without a beat means it is not running.
WAIT_BEFORE_EXPLAINING = dt.timedelta(minutes=2)


def beat(name: str, version: str | None = None) -> None:
    Heartbeat.objects.update_or_create(
        name=name,
        defaults={
            "last_seen": timezone.now(),
            "version": version or settings.NESTLOG_VERSION,
            "api_key_set": bool(settings.LLM_API_KEY),
        },
    )


def scheduler() -> Heartbeat | None:
    return Heartbeat.objects.filter(name="scheduler").first()
