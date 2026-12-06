import uuid
from pathlib import PurePath
from urllib.parse import urlsplit

from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

AREA = {"max_digits": 8, "decimal_places": 2, "validators": [MinValueValidator(0)]}


def photo_path(house, filename):
    return f"photos/house-{house.pk}-{uuid.uuid4().hex[:8]}{PurePath(filename).suffix.lower()}"


class House(models.Model):
    class Status(models.TextChoices):
        INQUIRED = "inquired", "Inquired"

    title = models.CharField(max_length=200)
    address = models.CharField(max_length=300, blank=True)
    status = models.CharField(max_length=20, choices=Status, default=Status.INQUIRED)
    living_area = models.DecimalField("living area (m²)", null=True, blank=True, **AREA)
    plot_area = models.DecimalField("plot (m²)", null=True, blank=True, **AREA)
    rooms = models.DecimalField(
        max_digits=3, decimal_places=1, null=True, blank=True, validators=[MinValueValidator(0)]
    )
    year_built = models.PositiveSmallIntegerField(
        null=True, blank=True, validators=[MinValueValidator(1800), MaxValueValidator(2100)]
    )
    heating = models.CharField(max_length=200, blank=True)
    hwb = models.DecimalField(
        "HWB (kWh/m²a)",
        max_digits=6,
        decimal_places=1,
        null=True,
        blank=True,
        validators=[MinValueValidator(0)],
        help_text="Heizwärmebedarf from the Energieausweis.",
    )
    notes = models.TextField("source and notes", blank=True)
    photo = models.ImageField(upload_to=photo_path, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return self.title

    @property
    def current_price(self):
        latest = self.prices.order_by("-date", "-id").first()
        return latest.price if latest else None

    @property
    def original_price(self):
        first = self.prices.order_by("date", "id").first()
        return first.price if first else None

    @property
    def price_per_m2(self):
        if not self.current_price or not self.living_area:
            return None
        return self.current_price / self.living_area

    @property
    def price_change(self):
        """Change from the original to the current price in %, or None if unchanged."""
        was, now = self.original_price, self.current_price
        if not was or now == was:
            return None
        return (now - was) / was * 100


class Listing(models.Model):
    """A listing page of a house. A house can have several, for example after a merge."""

    house = models.ForeignKey(House, on_delete=models.CASCADE, related_name="listings")
    url = models.URLField(max_length=500)
    willhaben_id = models.CharField(max_length=20, null=True, blank=True, unique=True)

    def __str__(self):
        if self.willhaben_id:
            return f"willhaben {self.willhaben_id}"
        return urlsplit(self.url).hostname or self.url


class PricePoint(models.Model):
    class Source(models.TextChoices):
        FETCHER = "fetcher", "Listing"
        MAIL = "mail", "Mail"
        MANUAL = "manual", "Entered by hand"

    house = models.ForeignKey(House, on_delete=models.CASCADE, related_name="prices")
    date = models.DateField()
    price = models.PositiveIntegerField("price (€)")
    source = models.CharField(max_length=10, choices=Source)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date", "-id"]

    def __str__(self):
        return f"{self.house}: {self.price} on {self.date}"
