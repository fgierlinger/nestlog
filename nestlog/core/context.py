from functools import cache

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import validate_email

from nestlog.core import activity, problems
from nestlog.core.models import House, Mail


def inbox(request):
    """The counts in the nav: unassigned mails, and what is new in Activity.

    Activity's are worked out only when a page shows the nav (templates call them).
    """
    if not request.user.is_authenticated:
        return {}
    return {
        "inbox_count": Mail.objects.filter(house=None).count(),
        "activity_count": cache(lambda: activity.unread(request.user)),
        "activity_warn": cache(lambda: bool(problems.current())),
    }


def footer(request):
    """The footer: houses looked at, the version, and whom to tell; before login only the
    love line."""
    if not request.user.is_authenticated:
        return {}
    contact = settings.CONTACT.strip()
    return {
        "footer": {
            "houses": cache(lambda: House.objects.count()),
            "found": cache(lambda: House.objects.filter(status=House.Status.BOUGHT).exists()),
            "version": settings.NESTLOG_VERSION,
            "contact": contact,
            "mail": _is_email(contact),
        }
    }


def _is_email(value: str) -> bool:
    try:
        validate_email(value)
    except ValidationError:
        return False
    return True
