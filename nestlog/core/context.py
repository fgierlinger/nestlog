from nestlog.core.models import Mail


def inbox(request):
    """The number of unassigned mails, for the count in the nav."""
    if not request.user.is_authenticated:
        return {}
    return {"inbox_count": Mail.objects.filter(house=None).count()}
