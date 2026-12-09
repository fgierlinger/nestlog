"""Quick entry: calls, viewings and notes with photos.

A viewing moves the house on by itself (as "nestlog"): one in the future to Viewing
scheduled, one today or earlier to Viewed, unless the house is further along.
"""

import io
import uuid

from django.core.files.base import ContentFile
from django.utils import timezone
from PIL import Image, ImageOps, UnidentifiedImageError

from nestlog.core.decisions import PIPELINE, advance_automatically
from nestlog.core.models import Entry, EntryPhoto, House

MAX_PHOTOS = 30
PHOTO_EDGE = 2048
THUMB_EDGE = 480

Status = House.Status


class PhotoError(ValueError):
    """Shown on the form."""


def check_photos(uploads, keeping: int = 0) -> None:
    if keeping + len(uploads) > MAX_PHOTOS:
        raise PhotoError(f"At most {MAX_PHOTOS} photos per entry.")
    for upload in uploads:
        try:
            Image.open(upload).verify()
        except (UnidentifiedImageError, OSError) as error:
            raise PhotoError(f"{upload.name} is not a photo.") from error
        finally:
            upload.seek(0)


def add_photos(entry: Entry, uploads) -> None:
    for upload in uploads:
        image = ImageOps.exif_transpose(Image.open(upload)).convert("RGB")
        name = f"{uuid.uuid4().hex[:12]}.jpg"
        shot = EntryPhoto(entry=entry)
        shot.file.save(name, ContentFile(_jpeg(image, PHOTO_EDGE)), save=False)
        shot.thumb.save(name, ContentFile(_jpeg(image, THUMB_EDGE)), save=False)
        shot.save()


def remove_photos(entry: Entry, ids) -> None:
    for shot in entry.photos.filter(pk__in=ids):
        shot.file.delete(save=False)
        shot.thumb.delete(save=False)
        shot.delete()


def _jpeg(image: Image.Image, edge: int) -> bytes:
    copy = image.copy()
    copy.thumbnail((edge, edge))
    out = io.BytesIO()
    copy.save(out, "JPEG", quality=85)
    return out.getvalue()


def move_status(entry: Entry) -> None:
    """A viewing schedules the house, or marks it viewed."""
    if entry.kind != Entry.Kind.VIEWING:
        return
    house = entry.house
    if house.status not in PIPELINE:  # rejected
        return
    upcoming = timezone.localtime(entry.at).date() > timezone.localdate()
    target = Status.VIEWING_SCHEDULED if upcoming else Status.VIEWED
    if PIPELINE.index(Status(house.status)) < PIPELINE.index(target):
        advance_automatically(house, target)


def delete(entry: Entry) -> None:
    remove_photos(entry, entry.photos.values_list("pk", flat=True))
    entry.delete()
