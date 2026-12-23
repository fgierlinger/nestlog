import mimetypes

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import connection
from django.db.models import Count, Q, Sum
from django.db.models.functions import TruncMonth
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from nestlog.core import (
    activity,
    auctions,
    backup,
    decisions,
    documents,
    entries,
    facts,
    health,
    intake,
    maklers,
    matching,
    timeline,
    valuation,
)
from nestlog.core import analysis as analyses
from nestlog.core.forms import (
    AddHouseForm,
    EditHouseForm,
    EntryForm,
    PasteLinkForm,
    PhotoForm,
    PriceForm,
    SearchProfileForm,
)
from nestlog.core.listings import willhaben_listing_id
from nestlog.core.models import (
    Analysis,
    Auction,
    AuctionCheck,
    Document,
    Entry,
    EntryPhoto,
    House,
    JobRun,
    LandPrice,
    LandPriceImport,
    Listing,
    Mail,
    MailboxState,
    PricePoint,
    SearchProfile,
    Vote,
)

VIEW_COOKIE = "nestlog_view"


@login_required
def houses(request):
    chosen = request.GET.get("view")
    view = chosen if chosen in ("list", "board") else request.COOKIES.get(VIEW_COOKIE, "list")
    all_houses = list(House.objects.all())
    new = activity.new_per_house(request.user)
    for house in all_houses:
        house.new_count = new.get(house.pk, 0)
    rejected = [h for h in all_houses if h.status == House.Status.REJECTED]
    active = [h for h in all_houses if h.status != House.Status.REJECTED]
    columns = [
        (status, [h for h in all_houses if h.status == status])
        for status in [*decisions.PIPELINE, House.Status.REJECTED]
    ]
    context = {"view": view, "active": active, "rejected": rejected, "columns": columns}
    response = render(request, "nestlog/houses.html", context)
    if chosen in ("list", "board"):
        response.set_cookie(VIEW_COOKIE, chosen, max_age=365 * 24 * 3600, samesite="Lax")
    return response


@login_required
def add_house(request):
    form = AddHouseForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        url = form.cleaned_data["listing_url"]
        listing_id = willhaben_listing_id(url) if url else None
        known = Listing.objects.filter(willhaben_id=listing_id).first() if listing_id else None
        if known:
            messages.info(request, "This listing is already in nestlog.")
            return redirect("house", pk=known.house_id)
        house = form.save(commit=False)
        house.created_by, house.origin = request.user, House.Origin.HAND
        house.save()
        facts.set_by_user(house, form.changed_data, request.user)
        if url:
            house.listings.create(url=url, willhaben_id=listing_id)
        if form.cleaned_data["price"] is not None:
            house.prices.create(
                date=timezone.localdate(),
                price=form.cleaned_data["price"],
                source=PricePoint.Source.MANUAL,
            )
        return redirect("house", pk=house.pk)
    return _add_page(request, form=form)


def _add_page(request, form=None, link_form=None):
    context = {"form": form or AddHouseForm(), "link_form": link_form or PasteLinkForm()}
    return render(request, "nestlog/add_house.html", context)


@login_required
def add_from_link(request):
    if request.method != "POST":
        return redirect("add_house")
    form = PasteLinkForm(request.POST)
    if not form.is_valid():
        return _add_page(request, link_form=form)
    url = form.cleaned_data["url"]
    listing_id = willhaben_listing_id(url)
    known = Listing.objects.filter(willhaben_id=listing_id).first()
    if known:
        messages.info(request, "This listing is already in nestlog.")
        return redirect("house", pk=known.house_id)
    house = intake.house_from_listing(url, listing_id, timezone.localdate(), user=request.user)
    return redirect("house", pk=house.pk)


def _house_page(request, house, price_form=None, photo_form=None):
    votes = decisions.current_votes(house)
    context = {
        "house": house,
        "pipeline": decisions.PIPELINE,
        "statuses": House.Status,
        "votes": votes,
        "my_vote": votes.get(request.user),
        "everyone_agrees": decisions.everyone_agrees(house),
        "vote_values": Vote.Value.choices,
        **timeline.for_page(
            house, request.GET.get("timeline", ""), show_all=request.GET.get("all") == "1"
        ),
        **_analysis_context(house),
        **_documents_context(house),
        "fact_hints": facts.hints(house),
        "address_suggestion": analyses.address_suggestion(house),
        **valuation.valuation_for(house),
        **decisions.steps(house),
        "price_form": price_form or PriceForm(initial={"date": timezone.localdate()}),
        "photo_form": photo_form or PhotoForm(),
    }
    return render(request, "nestlog/house.html", context)


@login_required
def house_detail(request, pk):
    house = get_object_or_404(House, pk=pk)
    activity.opened(request.user, house)
    return _house_page(request, house)


@login_required
def house_address(request, pk):
    """Use or dismiss the exact address the analysis found in a mail or document."""
    house = get_object_or_404(House, pk=pk)
    found = analyses.address_suggestion(house)
    if request.method == "POST" and found:
        if request.POST.get("action") == "use":
            house.address = found["address"]
            house.address_precision = House.Precision.EXACT
            house.save(update_fields=["address", "address_precision"])
            messages.info(request, "Address updated.")
        elif request.POST.get("action") == "dismiss":
            house.dismissed_address = found["address"]
            house.save(update_fields=["dismissed_address"])
    return redirect("house", pk=house.pk)


@login_required
def new_entry(request):
    initial = {"at": timezone.localtime().replace(second=0, microsecond=0)}
    if request.GET.get("house"):
        initial["house"] = request.GET["house"]
    if request.GET.get("kind") in Entry.Kind.values:
        initial["kind"] = request.GET["kind"]
    form = EntryForm(request.POST or None, initial=initial)
    return _save_entry(request, form, created=True)


@login_required
def edit_entry(request, pk):
    entry = get_object_or_404(Entry, pk=pk)
    form = EntryForm(request.POST or None, instance=entry)
    return _save_entry(request, form, created=False)


def _save_entry(request, form, created):
    photo_error = ""
    if request.method == "POST" and form.is_valid():
        uploads = request.FILES.getlist("photos")
        removing = [int(pk) for pk in request.POST.getlist("remove") if pk.isdigit()]
        keeping = 0 if created else form.instance.photos.exclude(pk__in=removing).count()
        try:
            entries.check_photos(uploads, keeping)
        except entries.PhotoError as error:
            photo_error = str(error)
        else:
            entry = form.save(commit=False)
            if created:
                entry.author = request.user
            else:
                entry.edited_by = request.user
            entry.save()
            if not created:
                entries.remove_photos(entry, removing)
            entries.add_photos(entry, uploads)
            entries.move_status(entry)
            return redirect(f"{reverse('house', args=[entry.house_id])}#timeline")
    context = {
        "form": form,
        "entry": None if created else form.instance,
        "photo_error": photo_error,
    }
    return render(request, "nestlog/entry_form.html", context)


@login_required
def delete_entry(request, pk):
    entry = get_object_or_404(Entry, pk=pk)
    house = entry.house_id
    if request.method == "POST":
        entries.delete(entry)
        messages.info(request, "Entry deleted.")
    return redirect(f"{reverse('house', args=[house])}#timeline")


@login_required
def entry_photo(request, pk):
    shot = get_object_or_404(EntryPhoto, pk=pk)
    file = shot.thumb if request.GET.get("thumb") else shot.file
    return FileResponse(file.open("rb"), content_type="image/jpeg")


@login_required
def inbox(request):
    waiting = Mail.objects.filter(house=None)
    context = {
        "mails": waiting.filter(discarded_at=None),
        "discarded": waiting.exclude(discarded_at=None).order_by("-discarded_at"),
        "houses": House.objects.order_by("title"),
    }
    return render(request, "nestlog/inbox.html", context)


@login_required
def discard_mail(request, pk):
    """The bin: a mail about no house leaves the Inbox and is never matched."""
    mail = get_object_or_404(Mail, pk=pk, house=None)
    if request.method == "POST":
        mail.discarded_at, mail.discarded_by = timezone.now(), request.user
        mail.save(update_fields=["discarded_at", "discarded_by"])
        messages.info(request, f"Discarded “{mail.subject or '(no subject)'}”.")
    return redirect("inbox")


@login_required
def restore_mail(request, pk):
    mail = get_object_or_404(Mail, pk=pk)
    if request.method == "POST":
        mail.discarded_at, mail.discarded_by = None, None
        mail.save(update_fields=["discarded_at", "discarded_by"])
    return redirect("inbox")


@login_required
def assign_mail(request, pk):
    mail = get_object_or_404(Mail, pk=pk)
    if request.method == "POST":
        house = House.objects.filter(pk=request.POST.get("house") or None).first()
        if house:
            matching.assign(mail, house, Mail.Match.HAND, user=request.user)
            messages.success(request, f"Mail assigned to {house.title}.")
        else:
            messages.error(request, "Choose a house.")
    return redirect("inbox")


@login_required
def unassign_mail(request, pk):
    """ "Not this house": the mail goes back to the Inbox and is not matched again."""
    mail = get_object_or_404(Mail, pk=pk)
    house = mail.house
    if request.method == "POST" and house:
        matching.send_back(mail)
        messages.info(request, "The mail is back in the Inbox.")
        return redirect("house", pk=house.pk)
    return redirect("inbox")


@login_required
def house_from_mail(request, pk):
    """A new house for an unassigned mail: from its willhaben listing, or from its subject."""
    mail = get_object_or_404(Mail, pk=pk)
    if request.method != "POST":
        return redirect("inbox")
    found = intake.listing_in_mail(mail)
    if found and (known := intake.known_house(found[1])):
        matching.assign(mail, known, Mail.Match.CODE, user=request.user)
        messages.info(request, "This listing is already in nestlog.")
        return redirect("house", pk=known.pk)
    house = intake.house_for_mail(mail, timezone.localdate(), user=request.user)
    matching.assign(mail, house, Mail.Match.NEW_HOUSE, user=request.user)
    if found and house.listing_snapshot:
        return redirect("house", pk=house.pk)
    messages.info(request, "House created from the mail. Add what you know about it.")
    return redirect("edit_house", pk=house.pk)


UPLOAD_LIMIT = 50 * 1024 * 1024


@login_required
def document_file(request, pk):
    """A document, shown in the browser (PDFs and images open directly)."""
    document = get_object_or_404(Document, pk=pk)
    response = FileResponse(document.file.open("rb"), content_type=document.content_type or None)
    response["Content-Disposition"] = _inline(document.name)
    return response


def _inline(name: str) -> str:
    from urllib.parse import quote

    ascii_name = name.encode("ascii", "replace").decode().replace('"', "")
    return f"inline; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name)}"


@login_required
def add_document(request, pk):
    """One or more PDFs or images, chosen or dropped on the Documents panel. Files of
    another type or over the limit are skipped and named; one analysis for the lot."""
    house = get_object_or_404(House, pk=pk)
    if request.method == "POST":
        added, skipped = [], []
        for upload in request.FILES.getlist("file"):
            content_type = upload.content_type or ""
            if content_type != "application/pdf" and not content_type.startswith("image/"):
                skipped.append(f"{upload.name} (only PDFs and images)")
            elif upload.size > UPLOAD_LIMIT:
                skipped.append(f"{upload.name} (larger than 50 MB)")
            else:
                name = documents.clean_name(upload.name)
                added.append(
                    documents.add(upload.read(), name, content_type, house=house, user=request.user)
                )
        if len(added) == 1:
            messages.success(request, f"Added {added[0].name}.")
        elif added:
            messages.success(request, f"Added {len(added)} documents.")
        if skipped:
            messages.error(request, f"Not added: {', '.join(skipped)}.")
        if not added and not skipped:
            messages.error(request, "Choose a PDF or an image.")
        if any(document.read_by_analysis for document in added):
            analyses.request_analysis(
                house, Analysis.Trigger.AUTO, timezone.localdate(), user=request.user
            )
    return redirect(f"{reverse('house', args=[pk])}#documents")


def _documents_context(house) -> dict:
    notes = {r.document.pk: r.note for r in documents.reading_plan(house)}
    return {
        "house": house,
        "documents": documents.for_house(house),
        "page_notes": notes,
        "pages_per_document": documents.PAGES_PER_DOCUMENT,
        "max_pages": settings.ANALYSIS_MAX_PAGES,
        "kinds": Document.Kind,
    }


@login_required
def edit_house(request, pk):
    house = get_object_or_404(House, pk=pk)
    form = EditHouseForm(request.POST or None, instance=house)
    house_documents = documents.for_house(house)
    if request.method == "POST" and form.is_valid():
        form.save()
        facts.set_by_user(house, form.changed_data, request.user)
        if form.cleaned_data["listing_url"]:
            intake.set_listing(house, form.cleaned_data["listing_url"], timezone.localdate())
        for document in house_documents:  # the kind of each document, from its drop-down
            kind = request.POST.get(f"kind-{document.pk}")
            if kind in Document.Kind.values and kind != document.kind:
                document.kind = kind
                document.save(update_fields=["kind"])
            if f"pages-from-{document.pk}" in request.POST:
                _set_page_range(document, request.POST)
        return redirect("house", pk=pk)
    for document in house_documents:  # counted once, shown next to the page range
        if not document.is_image:
            documents.page_count(document)
    context = {
        "house": house,
        "form": form,
        "documents": house_documents,
        "kinds": Document.Kind,
        "pages_per_document": documents.PAGES_PER_DOCUMENT,
        "max_pages": settings.ANALYSIS_MAX_PAGES,
    }
    return render(request, "nestlog/edit_house.html", context)


def _set_page_range(document, data) -> None:
    """The pages the analysis reads, from the edit page's from–to fields. An empty or
    invalid field is no limit; a backwards range is turned around."""

    def page(name):
        value = data.get(f"{name}-{document.pk}", "").strip()
        return int(value) if value.isdigit() and int(value) > 0 else None

    first, last = page("pages-from"), page("pages-to")
    if first and last and first > last:
        first, last = last, first
    if (first, last) != (document.pages_from, document.pages_to):
        document.pages_from, document.pages_to = first, last
        document.save(update_fields=["pages_from", "pages_to"])


@login_required
def add_price(request, pk):
    house = get_object_or_404(House, pk=pk)
    if request.method != "POST":
        return redirect("house", pk=pk)
    form = PriceForm(request.POST)
    if not form.is_valid():
        return _house_page(request, house, price_form=form)
    form.instance.house = house
    form.instance.source = PricePoint.Source.MANUAL
    form.save()
    return redirect("house", pk=pk)


@login_required
def house_photo(request, pk):
    house = get_object_or_404(House, pk=pk)
    if request.method == "POST":
        old = house.photo.name
        form = PhotoForm(request.POST, request.FILES, instance=house)
        if not form.is_valid():
            house.photo.name = old
            return _house_page(request, house, photo_form=form)
        form.save()
        if old:
            house.photo.storage.delete(old)
        return redirect("house", pk=pk)
    if not house.photo:
        raise Http404
    return _file_response(house.photo)


@login_required
def listing_photo(request, pk, position):
    snapshot = get_object_or_404(House, pk=pk).listing_snapshot
    photo = snapshot and snapshot.photos.filter(position=position).first()
    if not photo:
        raise Http404
    return _file_response(photo.file)


def _file_response(file):
    content_type = mimetypes.guess_type(file.name)[0] or "application/octet-stream"
    return FileResponse(file.open("rb"), content_type=content_type)


@login_required
def change_status(request, pk):
    return _decide(
        request,
        pk,
        lambda house: decisions.change_status(
            house, request.POST.get("status", ""), request.user, request.POST.get("note", "")
        ),
    )


@login_required
def reopen(request, pk):
    return _decide(
        request,
        pk,
        lambda house: decisions.reopen(house, request.user, request.POST.get("note", "")),
    )


@login_required
def vote(request, pk):
    return _decide(
        request,
        pk,
        lambda house: decisions.vote(
            house, request.user, request.POST.get("value", ""), request.POST.get("reason", "")
        ),
    )


def _analysis_context(house):
    latest = house.analyses.first()
    done = house.analyses.filter(state="done").first()
    profile = SearchProfile.load()
    waiting = latest and latest.state in ("pending", "running")
    auction = getattr(house, "auction", None)
    fetching = bool(auction and not auction.files_fetched)  # the court's files are on their way
    since = auction.decided_at if fetching else latest.created_at if waiting else None
    return {
        "fetching_files": fetching,
        "waiting_long": bool(since and timezone.now() - since > health.WAIT_BEFORE_EXPLAINING),
        "scheduler": health.scheduler(),
        "analysis": latest,
        "analysis_done": done,
        "analyses_enabled": analyses.analyses_enabled(),
        "analysis_total": sum(a.cost_usd or 0 for a in house.analyses.all()),
        "new_since": _new_since(house, done),
        "read_summary": _read_summary(done),
        "criteria_changed": bool(
            done
            and profile.changed_at
            and (not done.criteria_as_of or profile.changed_at > done.criteria_as_of)
        ),
    }


def _read_summary(done) -> str:
    """ "listing, 3 mails, 2 documents": what an analysis read (empty for older ones)."""
    inputs = (done.inputs or {}) if done else {}
    if "mail_ids" not in inputs:
        return ""
    parts = ["listing"] if inputs.get("snapshot") else []
    counted = [
        (inputs["mails"], "mail"),
        (len(inputs["documents"]), "document"),
        (len(inputs.get("entry_ids", [])), "note"),
    ]
    for count, word in counted:
        if count:
            parts.append(f"{count} {word}{'s' if count != 1 else ''}")
    return ", ".join(parts) or "facts and criteria only"


def _new_since(house, done) -> str:
    """ "1 mail, listing changed": what the analysis has not seen yet (empty when nothing)."""
    if not done or not done.inputs or "mail_ids" not in done.inputs:
        return ""
    seen_mails, seen_docs = set(done.inputs["mail_ids"]), set(done.inputs["document_ids"])
    mails = [m for m in analyses.analysable_mails(house) if m.pk not in seen_mails]
    new_docs = [r for r in documents.reading_plan(house) if r.document.pk not in seen_docs]
    seen_entries = set(done.inputs.get("entry_ids", []))
    new_entries = house.entries.exclude(pk__in=seen_entries).count()
    counts = [(len(mails), "mail"), (len(new_docs), "document"), (new_entries, "note")]
    found = [f"{n} {word}{'s' if n != 1 else ''}" for n, word in counts if n]
    snapshot = house.listing_snapshot
    if snapshot and f"{snapshot.taken_on:%d.%m.%Y}" != done.inputs.get("snapshot"):
        found.append("listing changed")
    return ", ".join(found)


@login_required
def request_analysis(request, pk):
    house = get_object_or_404(House, pk=pk)
    if request.method == "POST":
        if not analyses.analyses_enabled():
            messages.error(request, "Analyses need an API key (NESTLOG_LLM_API_KEY).")
        else:
            analyses.request_analysis(house, "manual", timezone.localdate(), user=request.user)
    return redirect(f"{reverse('house', args=[pk])}#analysis")


@login_required
def analysis_panel(request, pk):
    """The analysis panel alone; the house page polls it while an analysis runs."""
    house = get_object_or_404(House, pk=pk)
    context = {"house": house, **_analysis_context(house)}
    response = render(request, "nestlog/analysis.html", context)
    if context["analysis"] and context["analysis"].state == Analysis.State.DONE:
        # The last poll: the analysis may have filled facts, price, address and the
        # estimate too, so the open house page reloads once.
        response["HX-Refresh"] = "true"
    if request.GET.get("fetching") and not context["fetching_files"]:
        # The court's files are in: reload so they show under Documents.
        response["HX-Refresh"] = "true"
    return response


@login_required
def valuation_override(request, pk):
    house = get_object_or_404(House, pk=pk)
    error = ""
    if request.method == "POST":
        key = request.POST.get("key", "")
        try:
            value = valuation.parse_override(key, request.POST.get("value", ""))
        except ValueError as problem:
            error = str(problem)
        else:
            house.valuation_overrides.create(key=key, value=value, user=request.user)
    if request.headers.get("HX-Request"):
        context = {"house": house, "valuation_error": error, **valuation.valuation_for(house)}
        return render(request, "nestlog/valuation.html", context)
    if error:
        messages.error(request, error)
    return redirect(f"{reverse('house', args=[pk])}#valuation")


def _decide(request, pk, action):
    house = get_object_or_404(House, pk=pk)
    if request.method == "POST":
        try:
            action(house)
        except decisions.DecisionError as error:
            messages.error(request, str(error))
    return redirect(f"{reverse('house', args=[pk])}#decision")


@login_required
def criteria(request):
    profile = SearchProfile.load()
    form = SearchProfileForm(request.POST or None, instance=profile)
    if request.method == "POST" and form.is_valid():
        profile = form.save(commit=False)
        profile.changed_by = request.user
        profile.changed_at = timezone.now()
        profile.save()
        messages.info(request, "Search criteria saved.")
        return redirect("criteria")
    return render(request, "nestlog/criteria.html", {"form": form, "profile": profile})


@login_required
def activity_page(request):
    try:
        shown = max(activity.SHOWN, int(request.GET.get("shown", activity.SHOWN)))
    except ValueError:
        shown = activity.SHOWN
    context = activity.for_page(request.user, request.GET.get("group", ""), shown)
    return render(request, "nestlog/activity.html", context)


@login_required
def maklers_page(request):
    query = request.GET.get("q", "").strip()
    context = {"companies": maklers.directory(query), "query": query}
    return render(request, "nestlog/maklers.html", context)


@login_required
def auctions_page(request):
    everything = auctions.upcoming()
    show = request.GET.get("show", "")
    dismissed = [a for a in everything if a.decision == Auction.Decision.DISMISS]
    if show == "all":
        shown = [a for a in everything if a.decision != Auction.Decision.DISMISS]
    elif show == "dismissed":
        shown = dismissed
    else:
        show, shown = "", auctions.suitable(everything)
    context = {
        "auctions": shown,
        "show": show,
        "total": len(everything) - len(dismissed),
        "dismissed": len(dismissed),
        "waiting": auctions.waiting(everything) if not show else 0,
    }
    return render(request, "nestlog/auctions.html", context)


@login_required
def watch_auction(request, pk):
    if request.method != "POST":
        return redirect("auctions")
    house = auctions.watch(get_object_or_404(Auction, pk=pk), request.user)
    return redirect("house", pk=house.pk)


@login_required
def dismiss_auction(request, pk):
    if request.method == "POST":
        auctions.dismiss(get_object_or_404(Auction, pk=pk), request.user)
    return redirect(_back_to_auctions(request))


@login_required
def undo_auction(request, pk):
    if request.method == "POST":
        auctions.undo(get_object_or_404(Auction, pk=pk))
    return redirect(_back_to_auctions(request))


def _back_to_auctions(request) -> str:
    show = request.POST.get("show", "")
    return reverse("auctions") + (f"?show={show}" if show in ("all", "dismissed") else "")


@login_required
def auction_photo(request, pk):
    auction = get_object_or_404(Auction, pk=pk)
    if not auction.photo:
        raise Http404
    return _file_response(auction.photo)


@login_required
def manage(request):
    # Done analyses, and failed ones the provider still billed (an answer cut off, say).
    billed = Analysis.objects.filter(Q(state=Analysis.State.DONE) | Q(cost_usd__gt=0))
    now = timezone.localtime()
    this_month = billed.filter(created_at__year=now.year, created_at__month=now.month)
    counts = {
        "count": Count("id", filter=Q(state=Analysis.State.DONE)),
        "failed": Count("id", filter=~Q(state=Analysis.State.DONE)),
        "cost": Sum("cost_usd"),
    }
    per_month = (
        billed.annotate(month=TruncMonth("created_at"))
        .values("month")
        .annotate(**counts)
        .order_by("-month")
    )
    per_house = (
        House.objects.filter(analyses__in=billed)
        .annotate(
            count=Count("analyses", filter=Q(analyses__state=Analysis.State.DONE)),
            cost=Sum("analyses__cost_usd"),
        )
        .order_by("-cost", "title")
    )
    context = {
        "this_month": this_month.aggregate(**counts),
        "overall": billed.aggregate(**counts),
        "per_month": per_month,
        "per_house": per_house,
        "analyses": Analysis.objects.select_related("house")[:200],
        "auction_checks": _auction_checks(now),
        "auction_job": JobRun.objects.filter(name="check_auctions").first(),
        "auctions_upcoming": len(auctions.upcoming()),
        "scheduler": health.scheduler(),
        "snapshot": backup.status(),
        "storage": backup.storage(),
        "version": settings.NESTLOG_VERSION,
        "land_prices": LandPrice.objects.values("year")
        .annotate(count=Count("id"))
        .order_by("-year")
        .first(),
        "land_price_error": LandPriceImport.objects.exclude(error="").first(),
        "land_price_import": LandPriceImport.objects.filter(error="").first(),
        "land_price_check": JobRun.objects.filter(name="update_land_prices").first(),
        "mail_enabled": bool(settings.IMAP_HOST),
        "mailbox": MailboxState.objects.first(),
        "mail_count": Mail.objects.count(),
        "mail_unassigned": Mail.objects.filter(house=None).count(),
    }
    return render(request, "nestlog/manage.html", context)


def _auction_checks(now) -> dict:
    billed = AuctionCheck.objects.filter(Q(error="") | Q(cost_usd__gt=0))
    counts = {"count": Count("id"), "cost": Sum("cost_usd")}
    return {
        "this_month": billed.filter(at__year=now.year, at__month=now.month).aggregate(**counts),
        "overall": billed.aggregate(**counts),
    }


def healthz(request):
    """For the container healthcheck: answers only if the database does."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")
    return JsonResponse({"status": "ok"})
