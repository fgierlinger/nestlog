"""The decision workflow: status changes and votes, with their rules."""

from django.contrib.auth import get_user_model
from django.db import transaction

from nestlog.core.models import House, StatusChange, Vote

Status = House.Status
# The order of the step bar and the pipeline board; Rejected stands apart.
PIPELINE = [s for s in Status if s != Status.REJECTED]


class DecisionError(Exception):
    """A status change the rules do not allow; the message is shown to the user."""


def current_votes(house) -> dict:
    """Each active user's latest vote (or None), in a stable order."""
    users = get_user_model().objects.filter(is_active=True).order_by("username")
    latest = {}
    for vote in house.votes.select_related("user"):
        latest.setdefault(vote.user_id, vote)
    return {user: latest.get(user.pk) for user in users}


def everyone_agrees(house) -> bool:
    votes = current_votes(house).values()
    return bool(votes) and all(v and v.value == Vote.Value.UP for v in votes)


def change_status(house, to: str, user, note: str = "") -> None:
    if to not in Status.values:
        raise DecisionError("Unknown status.")
    if to == house.status:
        return
    if house.status == Status.REJECTED:
        raise DecisionError("Reopen the house first.")
    if to == Status.REJECTED and not note.strip():
        raise DecisionError("Rejecting needs a reason.")
    if to == Status.OFFER_MADE and not everyone_agrees(house):
        raise DecisionError("An offer needs 👍 from both of you.")
    if to == Status.BOUGHT and house.status != Status.OFFER_MADE:
        raise DecisionError("Only a house with an offer can be bought.")
    _record(house, to, user, note)


def reopen(house, user, note: str) -> None:
    if house.status != Status.REJECTED:
        raise DecisionError("The house is not rejected.")
    if not note.strip():
        raise DecisionError("Reopening needs a reason.")
    rejection = house.status_changes.filter(to_status=Status.REJECTED).first()
    _record(house, rejection.from_status if rejection else Status.WATCHING, user, note)


def vote(house, user, value: str, reason: str = "") -> None:
    if value not in Vote.Value.values:
        raise DecisionError("Unknown vote.")
    house.votes.create(user=user, value=value, reason=reason.strip(), status=house.status)


@transaction.atomic
def advance_automatically(house, to: str) -> None:
    """A step nestlog takes by itself (e.g. the first mail); shown as made by "nestlog"."""
    _record(house, to, None, "")


def _record(house, to, user, note):
    StatusChange.objects.create(
        house=house, from_status=house.status, to_status=to, user=user, note=note.strip()
    )
    house.status = to
    house.save(update_fields=["status"])


def history(house) -> list:
    """Status changes and votes, newest first."""
    entries = [*house.status_changes.select_related("user"), *house.votes.select_related("user")]
    return sorted(entries, key=lambda e: (e.at, e.pk), reverse=True)


def steps(house) -> dict:
    """What the Decision panel needs: the step bar position and the next status."""
    position = house.status
    if house.status == Status.REJECTED:
        rejection = house.status_changes.filter(to_status=Status.REJECTED).first()
        position = rejection.from_status if rejection else Status.WATCHING
    index = PIPELINE.index(Status(position))
    following = PIPELINE[index + 1] if index + 1 < len(PIPELINE) else None
    return {
        "step_index": index,
        "next_status": None if house.status == Status.REJECTED else following,
    }
