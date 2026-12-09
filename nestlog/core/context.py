from functools import cache

from nestlog.core import activity, problems
from nestlog.core.models import Mail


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
