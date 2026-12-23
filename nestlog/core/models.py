import uuid
from pathlib import PurePath
from urllib.parse import urlsplit

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

AREA = {"max_digits": 8, "decimal_places": 2, "validators": [MinValueValidator(0)]}


def photo_path(house, filename):
    return f"photos/house-{house.pk}-{uuid.uuid4().hex[:8]}{PurePath(filename).suffix.lower()}"


class House(models.Model):
    class Status(models.TextChoices):
        WATCHING = "watching", "Watching"
        INQUIRED = "inquired", "Inquired"
        DOCUMENTS_RECEIVED = "documents_received", "Documents received"
        VIEWING_SCHEDULED = "viewing_scheduled", "Viewing scheduled"
        VIEWED = "viewed", "Viewed"
        SHORTLISTED = "shortlisted", "Shortlisted"
        OFFER_MADE = "offer_made", "Offer made"
        BOUGHT = "bought", "Bought"
        REJECTED = "rejected", "Rejected"

    title = models.CharField(max_length=200)
    address = models.CharField(max_length=300, blank=True)

    class Precision(models.TextChoices):
        APPROXIMATE = "approximate", "approximate"
        EXACT = "exact", "exact"

    address_precision = models.CharField(max_length=12, choices=Precision, blank=True)
    # An address the analysis found and the couple dismissed; not offered again.
    dismissed_address = models.CharField(max_length=300, blank=True)
    status = models.CharField(max_length=20, choices=Status, default=Status.WATCHING)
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
    # The makler: from the listing, the makler's mails, the analysis or typed by hand.
    contact_company = models.CharField("company", max_length=200, blank=True)
    contact_person = models.CharField("contact person", max_length=200, blank=True)
    contact_phone = models.CharField("phone", max_length=50, blank=True)
    contact_email = models.EmailField("mail", blank=True)
    # Picked by hand when no listing says where the house is (Statistik Austria code).
    municipality_code = models.CharField(max_length=6, blank=True)
    photo = models.ImageField(upload_to=photo_path, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Origin(models.TextChoices):
        HAND = "hand", "by hand"
        WILLHABEN = "willhaben", "from willhaben"
        MAIL = "mail", "from a mail"
        AUCTION = "auction", "from an auction"

    # Who added the house and from what; empty for houses from before 0.23 (and nestlog).
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    origin = models.CharField(max_length=10, choices=Origin, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return self.title

    @property
    def verdict(self):
        """The verdict of the newest finished analysis, or ""."""
        done = self.analyses.filter(state="done").first()
        return done.verdict if done else ""

    @property
    def willhaben_listing(self):
        return self.listings.exclude(willhaben_id=None).first()

    @property
    def listing_snapshot(self):
        listing = self.willhaben_listing
        return listing.latest_snapshot if listing else None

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
    checked_on = models.DateField(null=True, blank=True)
    offline_since = models.DateField(null=True, blank=True)
    offline_noticed_at = models.DateTimeField(null=True, blank=True)
    read_failing_since = models.DateField(null=True, blank=True)
    # Where the listing says the house is; used to find the land price.
    province = models.CharField(max_length=50, blank=True)
    district = models.CharField(max_length=100, blank=True)
    municipality = models.CharField(max_length=100, blank=True)
    post_code = models.CharField(max_length=10, blank=True)

    def __str__(self):
        if self.willhaben_id:
            return f"willhaben {self.willhaben_id}"
        return urlsplit(self.url).hostname or self.url

    @property
    def latest_snapshot(self):
        return self.snapshots.order_by("-taken_on", "-id").first()


def listing_photo_path(photo, filename):
    return (
        f"listing-photos/listing-{photo.snapshot.listing_id}/"
        f"{uuid.uuid4().hex[:12]}{PurePath(filename).suffix.lower()}"
    )


class ListingSnapshot(models.Model):
    """The listing as read on one day; a new one only when something changed."""

    listing = models.ForeignKey(Listing, on_delete=models.CASCADE, related_name="snapshots")
    taken_on = models.DateField()
    title = models.CharField(max_length=300)
    description = models.TextField(blank=True)
    facts = models.JSONField(default=dict)
    photo_urls = models.JSONField(default=list)

    class Meta:
        ordering = ["-taken_on", "-id"]

    def __str__(self):
        return f"{self.listing} as of {self.taken_on}"


class ListingPhoto(models.Model):
    snapshot = models.ForeignKey(ListingSnapshot, on_delete=models.CASCADE, related_name="photos")
    position = models.PositiveSmallIntegerField()
    source_url = models.URLField(max_length=500)
    file = models.ImageField(upload_to=listing_photo_path)

    class Meta:
        ordering = ["position"]

    def __str__(self):
        return f"{self.snapshot}, photo {self.position}"


class PricePoint(models.Model):
    class Source(models.TextChoices):
        FETCHER = "fetcher", "Listing"
        MAIL = "mail", "Mail"
        DOCUMENT = "document", "Document"
        AUCTION = "auction", "Court valuation (Schätzwert)"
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


class JobRun(models.Model):
    """When a background job last succeeded."""

    name = models.CharField(max_length=50, unique=True)
    last_success = models.DateTimeField()

    def __str__(self):
        return f"{self.name}: {self.last_success}"


class StatusChange(models.Model):
    house = models.ForeignKey(House, on_delete=models.CASCADE, related_name="status_changes")
    from_status = models.CharField(max_length=20, choices=House.Status)
    to_status = models.CharField(max_length=20, choices=House.Status)
    # Empty for changes nestlog made by itself.
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    note = models.TextField(blank=True)
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-at", "-id"]

    def __str__(self):
        return f"{self.house}: {self.from_status} → {self.to_status}"


class Vote(models.Model):
    class Value(models.TextChoices):
        UP = "up", "👍"
        MAYBE = "maybe", "🤔"
        DOWN = "down", "👎"

    house = models.ForeignKey(House, on_delete=models.CASCADE, related_name="votes")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    value = models.CharField(max_length=5, choices=Value)
    reason = models.TextField(blank=True)
    status = models.CharField("status at the time", max_length=20, choices=House.Status)
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-at", "-id"]

    def __str__(self):
        return f"{self.user} {self.get_value_display()} {self.house}"


class SearchProfile(models.Model):
    """The household's one set of search criteria; every verdict is judged against it."""

    max_price = models.PositiveIntegerField("maximum price (€)", null=True, blank=True)
    comfortable_price = models.PositiveIntegerField("comfortable price (€)", null=True, blank=True)
    financing = models.TextField("financing notes", blank=True)
    region = models.TextField(blank=True)
    commute = models.TextField("commute anchors", blank=True)
    must_haves = models.TextField("must-haves", blank=True)
    nice_to_haves = models.TextField("nice-to-haves", blank=True)
    deal_breakers = models.TextField(
        "deal-breakers",
        blank=True,
        help_text="A deal-breaker makes the verdict − unless the analysis finds a way around it.",
    )
    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL
    )
    changed_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return "Search criteria"

    @classmethod
    def load(cls):
        profile, _ = cls.objects.get_or_create(pk=1)
        return profile


class Analysis(models.Model):
    """One LLM analysis of a house. Every version is kept."""

    class State(models.TextChoices):
        PENDING = "pending", "Waiting"
        RUNNING = "running", "In progress"
        DONE = "done", "Done"
        FAILED = "failed", "Failed"

    class Trigger(models.TextChoices):
        AUTO = "auto", "Automatic"
        MANUAL = "manual", "Requested"

    house = models.ForeignKey(House, on_delete=models.CASCADE, related_name="analyses")
    state = models.CharField(max_length=10, choices=State, default=State.PENDING)
    trigger = models.CharField(max_length=10, choices=Trigger)
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL
    )
    created_at = models.DateTimeField(auto_now_add=True)
    requested_on = models.DateField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    version = models.PositiveIntegerField(null=True, blank=True)
    model = models.CharField(max_length=100, blank=True)
    inputs = models.JSONField(default=dict)
    criteria_as_of = models.DateTimeField(null=True, blank=True)
    summary = models.TextField(blank=True)
    questions = models.JSONField(default=list)
    advice = models.JSONField(default=list)
    verdict = models.CharField(max_length=1, blank=True)
    verdict_reason = models.TextField(blank=True)
    verdict_explanation = models.TextField(blank=True)
    valuation = models.JSONField(default=dict, blank=True)
    # {"address": …, "found_in": …} when a mail or document names the exact address.
    address_found = models.JSONField(default=dict, blank=True)
    # {"hwb": {"value": 46, "found_in": "Exposé.pdf"}, …} as the model found them.
    facts_found = models.JSONField(default=dict, blank=True)
    input_tokens = models.PositiveIntegerField(default=0)
    output_tokens = models.PositiveIntegerField(default=0)
    cache_read_tokens = models.PositiveIntegerField(default=0)
    cache_write_tokens = models.PositiveIntegerField(default=0)
    cost_usd = models.DecimalField(max_digits=10, decimal_places=4, null=True, blank=True)
    error = models.TextField(blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        verbose_name_plural = "analyses"

    def __str__(self):
        return f"{self.house}: analysis {self.version or self.get_state_display()}"


class Heartbeat(models.Model):
    """A background service reporting that it is alive, and which version it runs."""

    name = models.CharField(max_length=50, unique=True)
    last_seen = models.DateTimeField()
    version = models.CharField(max_length=30)
    api_key_set = models.BooleanField(default=False)

    def __str__(self):
        return f"{self.name} {self.version}, last seen {self.last_seen}"


class LandPrice(models.Model):
    """Average building-plot price of a municipality or district (Statistik Austria)."""

    year = models.PositiveSmallIntegerField()
    province = models.CharField(max_length=50)
    district_code = models.CharField(max_length=5)
    district = models.CharField(max_length=100)
    municipality_code = models.CharField(max_length=6, blank=True)  # empty: district average
    municipality = models.CharField(max_length=100, blank=True)
    eur_per_m2 = models.DecimalField(max_digits=8, decimal_places=1)

    class Meta:
        indexes = [models.Index(fields=["municipality"]), models.Index(fields=["district"])]

    def __str__(self):
        return f"{self.municipality or self.district + ' (district)'}: {self.eur_per_m2} €/m²"


class LandPriceImport(models.Model):
    year = models.PositiveSmallIntegerField()
    at = models.DateTimeField(auto_now_add=True)
    rows = models.PositiveIntegerField(default=0)
    error = models.TextField(blank=True)

    class Meta:
        ordering = ["-at", "-id"]

    def __str__(self):
        return f"{self.year}: {self.error or self.rows}"


class FactSource(models.Model):
    """Where a key fact, the address or the price came from; no row means unknown."""

    class Source(models.TextChoices):
        LISTING = "listing", "listing"
        MAIL = "mail", "mail"
        ANALYSIS = "analysis", "analysis"
        USER = "user", "entered by hand"

    house = models.ForeignKey(House, on_delete=models.CASCADE, related_name="fact_sources")
    field = models.CharField(max_length=20)
    source = models.CharField(max_length=10, choices=Source)
    found_in = models.CharField(max_length=300, blank=True)  # mail date or document name
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL
    )
    at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["house", "field"], name="one_source_per_fact")
        ]

    def __str__(self):
        return f"{self.house}: {self.field} from {self.source}"


class ValuationOverride(models.Model):
    """A valuation assumption set by hand; the newest per key wins, empty means reset."""

    class Key(models.TextChoices):
        LAND_PRICE = "land_price", "land price"
        CONSTRUCTION_COST = "construction_cost", "construction cost"
        CONDITION_FACTOR = "condition_factor", "condition factor"

    house = models.ForeignKey(House, on_delete=models.CASCADE, related_name="valuation_overrides")
    key = models.CharField(max_length=20, choices=Key)
    value = models.DecimalField(max_digits=10, decimal_places=3, null=True, blank=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-at", "-id"]

    def __str__(self):
        return f"{self.house}: {self.key} = {self.value}"


class Mail(models.Model):
    """One mail from the inquiry folder, kept as the raw .eml it arrived as."""

    class Direction(models.TextChoices):
        IN = "in", "Received"
        OUT = "out", "Sent"

    class Match(models.TextChoices):
        CODE = "code", "matched by willhaben code"
        REPLY = "reply", "matched by reply"
        TITLE = "title", "matched by title"
        MAKLER = "makler", "matched by makler"
        HAND = "hand", "assigned"
        NEW_HOUSE = "new_house", "new house from this mail"

    message_id = models.CharField(max_length=998, unique=True)
    file = models.FileField(upload_to="mails/%Y/%m/")
    direction = models.CharField(max_length=3, choices=Direction, default=Direction.IN)
    sender = models.CharField(max_length=500, blank=True)
    to = models.TextField(blank=True)
    subject = models.CharField(max_length=500, blank=True)
    date = models.DateTimeField()
    text = models.TextField(blank=True)
    house = models.ForeignKey(
        House, null=True, blank=True, on_delete=models.SET_NULL, related_name="mails"
    )
    matched_by = models.CharField(max_length=10, choices=Match, blank=True)
    assigned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    # Sent back with "Not this house": nestlog leaves it for a person to assign.
    no_auto_match = models.BooleanField(default=False)
    # Put in the bin from the Inbox: about no house (newsletters, tips, ads); never matched.
    discarded_at = models.DateTimeField(null=True, blank=True)
    discarded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    documents_extracted = models.BooleanField(default=False)
    # The HTML part's links, [{"text", "url"}]; None until read (mails from before).
    links = models.JSONField(null=True, blank=True)
    fetched_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date", "-id"]

    def __str__(self):
        return self.subject or self.message_id


class MailboxState(models.Model):
    """Where reading the inquiry folder got to, and how the last check went."""

    uidvalidity = models.BigIntegerField(null=True)
    last_uid = models.BigIntegerField(default=0)
    last_attempt = models.DateTimeField(null=True)
    last_check = models.DateTimeField(null=True)  # the last check that got through
    error = models.TextField(blank=True)

    def __str__(self):
        return f"UID {self.last_uid} of {self.uidvalidity}"

    @classmethod
    def load(cls):
        state, _ = cls.objects.get_or_create(pk=1)
        return state


class Document(models.Model):
    """A file about a house: a mail's attachment, or added by hand."""

    class Kind(models.TextChoices):
        EXPOSE = "expose", "Exposé"
        FLOOR_PLAN = "floor_plan", "Floor plan"
        ENERGY_CERTIFICATE = "energy_certificate", "Energy certificate"
        VALUATION_REPORT = "valuation_report", "Valuation report (Gutachten)"
        OTHER = "other", "Other"

    # An attachment belongs to its mail and shows on the mail's house; an upload to a house.
    mail = models.ForeignKey(
        Mail, null=True, blank=True, on_delete=models.CASCADE, related_name="documents"
    )
    house = models.ForeignKey(
        House, null=True, blank=True, on_delete=models.CASCADE, related_name="documents"
    )
    file = models.FileField(upload_to="documents/%Y/%m/")
    name = models.CharField(max_length=255)
    size = models.PositiveIntegerField(default=0)
    content_type = models.CharField(max_length=100, blank=True)
    sha256 = models.CharField(max_length=64, db_index=True)
    kind = models.CharField(max_length=20, choices=Kind, default=Kind.OTHER)
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    added_at = models.DateTimeField(auto_now_add=True)
    page_count = models.PositiveIntegerField(null=True, blank=True)  # PDFs; counted once
    unreadable = models.BooleanField(default=False)  # a PDF that cannot be opened
    # The pages of a PDF the analysis reads; both empty = the first PAGES_PER_DOCUMENT.
    pages_from = models.PositiveIntegerField(null=True, blank=True)
    pages_to = models.PositiveIntegerField(null=True, blank=True)

    class Meta:
        ordering = ["added_at", "id"]

    def __str__(self):
        return self.name

    @property
    def is_image(self) -> bool:
        return self.content_type.startswith("image/")

    @property
    def has_page_range(self) -> bool:
        """Someone set which pages to read; from or to alone is enough."""
        return self.pages_from is not None or self.pages_to is not None

    @property
    def read_by_analysis(self) -> bool:
        """Exposé, floor plans and energy certificates go to the LLM; "Other" does not (cost)."""
        return self.kind in ANALYSED_KINDS


ANALYSED_KINDS = {
    Document.Kind.EXPOSE,
    Document.Kind.FLOOR_PLAN,
    Document.Kind.ENERGY_CERTIFICATE,
    Document.Kind.VALUATION_REPORT,
}


class Entry(models.Model):
    """A call, viewing or note the couple logged; shown in the timeline, read by the analysis."""

    class Kind(models.TextChoices):
        CALL = "call", "Call"
        VIEWING = "viewing", "Viewing"
        NOTE = "note", "Note"

    house = models.ForeignKey(House, on_delete=models.CASCADE, related_name="entries")
    kind = models.CharField(max_length=10, choices=Kind, default=Kind.NOTE)
    at = models.DateTimeField("when")
    with_whom = models.CharField("with", max_length=200, blank=True)
    text = models.TextField("what was said or seen")
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    edited_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-at", "-id"]
        verbose_name_plural = "entries"

    def __str__(self):
        return f"{self.house}: {self.title}"

    @property
    def title(self) -> str:
        if self.kind == self.Kind.CALL:
            return f"Call with {self.with_whom}" if self.with_whom else "Call"
        if self.kind == self.Kind.VIEWING:
            return f"Viewing with {self.with_whom}" if self.with_whom else "Viewing"
        return "Note"


class EntryPhoto(models.Model):
    """A photo of an entry, scaled to at most 2048 px, with a small thumbnail."""

    entry = models.ForeignKey(Entry, on_delete=models.CASCADE, related_name="photos")
    file = models.ImageField(upload_to="entries/%Y/%m/")
    thumb = models.ImageField(upload_to="entries/%Y/%m/thumbs/")

    class Meta:
        ordering = ["id"]

    def __str__(self):
        return self.file.name


class ActivityRead(models.Model):
    """When someone last opened Activity: what happened after that is new to them."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="activity_read"
    )
    at = models.DateTimeField()

    def __str__(self):
        return f"{self.user} read activity up to {self.at}"


class HouseVisit(models.Model):
    """When someone last opened a house: what happened to it after that is new to them."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    house = models.ForeignKey(House, on_delete=models.CASCADE, related_name="visits")
    at = models.DateTimeField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "house"], name="one_visit_per_user_and_house")
        ]

    def __str__(self):
        return f"{self.user} opened {self.house} at {self.at}"


def auction_photo_path(auction, filename):
    return f"auction-photos/{uuid.uuid4().hex[:12]}{PurePath(filename).suffix.lower()}"


class Auction(models.Model):
    """An upcoming court foreclosure sale of one property, from the Ediktsdatei.

    One per land register entry (KG/EZ, and BLNr for a flat): a postponement is a new edict
    for the same auction. It becomes a House only when the couple decide to watch it.
    """

    register_key = models.CharField(max_length=50, unique=True)
    edict_id = models.CharField(max_length=32)  # the newest edict about it
    edict_kind = models.CharField(max_length=50)
    title = models.CharField(max_length=300)
    court = models.CharField(max_length=200)
    case_number = models.CharField(max_length=50)
    changed_on = models.DateField(null=True, blank=True)
    auction_at = models.DateTimeField(null=True, blank=True)
    place = models.CharField(max_length=300, blank=True)
    street = models.CharField(max_length=300, blank=True)
    post_code = models.CharField(max_length=10, blank=True)
    town = models.CharField(max_length=200, blank=True)
    category = models.CharField(max_length=200, blank=True)
    description = models.TextField(blank=True)
    plot_area = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    living_area = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    estimate = models.PositiveIntegerField("Schätzwert (€)", null=True, blank=True)
    minimum_bid = models.PositiveIntegerField("Geringstes Gebot (€)", null=True, blank=True)
    files = models.JSONField(default=list)  # [[kind, name, url], …]
    photo_urls = models.JSONField(default=list)
    photo = models.ImageField(upload_to=auction_photo_path, blank=True)
    # In the newest search: an auction the site no longer lists has been sold or called off.
    listed = models.BooleanField(default=True)
    first_seen_at = models.DateTimeField(auto_now_add=True)

    class Decision(models.TextChoices):
        WATCH = "watch", "Watch"
        DISMISS = "dismiss", "Not for us"

    decision = models.CharField(max_length=10, choices=Decision, blank=True)
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    decided_at = models.DateTimeField(null=True, blank=True)
    house = models.OneToOneField(
        House, null=True, blank=True, on_delete=models.SET_NULL, related_name="auction"
    )
    # Watched: the edict's files are downloaded to the house by the scheduler.
    files_fetched = models.BooleanField(default=False)

    class Meta:
        ordering = ["auction_at", "id"]

    def __str__(self):
        return f"{self.title} ({self.court} {self.case_number})"

    @property
    def edict_url(self) -> str:
        return (
            f"https://edikte.justiz.gv.at/edikte/ex/exedi3.nsf/alldoc/{self.edict_id}!OpenDocument"
        )

    @property
    def address(self) -> str:
        town = " ".join(part for part in (self.post_code, self.town) if part)
        return ", ".join(part for part in (self.street, town) if part)


class EdictRead(models.Model):
    """An edict nestlog has read, so each edict's page is read only once."""

    edict_id = models.CharField(max_length=32, unique=True)
    kind = models.CharField(max_length=50)
    auction = models.ForeignKey(
        Auction, null=True, blank=True, on_delete=models.SET_NULL, related_name="edicts"
    )
    read_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.kind} {self.edict_id}"


class AuctionCheck(models.Model):
    """A cheap LLM verdict on an auction against the search criteria. The newest counts."""

    auction = models.ForeignKey(Auction, on_delete=models.CASCADE, related_name="checks")
    at = models.DateTimeField(auto_now_add=True)
    criteria_as_of = models.DateTimeField(null=True, blank=True)
    model = models.CharField(max_length=100, blank=True)
    verdict = models.CharField(max_length=1, blank=True)
    verdict_reason = models.TextField(blank=True)
    input_tokens = models.PositiveIntegerField(default=0)
    output_tokens = models.PositiveIntegerField(default=0)
    cost_usd = models.DecimalField(max_digits=10, decimal_places=4, null=True, blank=True)
    error = models.TextField(blank=True)

    class Meta:
        ordering = ["-at", "-id"]

    def __str__(self):
        return f"{self.auction}: {self.verdict or self.error}"


class AuctionNews(models.Model):
    """What the Ediktsdatei said about a watched auction after the couple chose to watch it."""

    class Kind(models.TextChoices):
        MOVED = "moved", "moved"
        CORRECTED = "corrected", "corrected"
        SOLD = "sold", "sold"
        CALLED_OFF = "called_off", "called off"
        UNLISTED = "unlisted", "no longer listed"

    auction = models.ForeignKey(Auction, on_delete=models.CASCADE, related_name="news")
    kind = models.CharField(max_length=12, choices=Kind)
    at = models.DateTimeField(auto_now_add=True)
    auction_at = models.DateTimeField(null=True, blank=True)  # the new date, when moved
    sale_price = models.PositiveIntegerField(null=True, blank=True)
    edict_id = models.CharField(max_length=32, blank=True)

    class Meta:
        ordering = ["-at", "-id"]
        verbose_name_plural = "auction news"

    def __str__(self):
        return f"{self.auction}: {self.get_kind_display()}"
