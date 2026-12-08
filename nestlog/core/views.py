import mimetypes

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import connection
from django.db.models import Count, Sum
from django.db.models.functions import TruncMonth
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone

from nestlog.core import analysis as analyses
from nestlog.core import decisions, documents, health, intake, matching, valuation
from nestlog.core.forms import (
    AddHouseForm,
    EditHouseForm,
    PasteLinkForm,
    PhotoForm,
    PriceForm,
    SearchProfileForm,
)
from nestlog.core.listings import willhaben_listing_id
from nestlog.core.models import (
    Analysis,
    Document,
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
        house = form.save()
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
    house = intake.house_from_listing(url, listing_id, timezone.localdate())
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
        "history": decisions.history(house),
        **_analysis_context(house),
        **_documents_context(house),
        **valuation.valuation_for(house),
        **decisions.steps(house),
        "price_form": price_form or PriceForm(initial={"date": timezone.localdate()}),
        "photo_form": photo_form or PhotoForm(),
    }
    return render(request, "nestlog/house.html", context)


@login_required
def house_detail(request, pk):
    return _house_page(request, get_object_or_404(House, pk=pk))


@login_required
def inbox(request):
    context = {
        "mails": Mail.objects.filter(house=None),
        "houses": House.objects.order_by("title"),
    }
    return render(request, "nestlog/inbox.html", context)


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
    house = intake.house_for_mail(mail, timezone.localdate())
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
    house = get_object_or_404(House, pk=pk)
    if request.method == "POST":
        upload = request.FILES.get("file")
        kind = request.POST.get("kind") or None  # None: from the file name
        content_type = (upload.content_type if upload else "") or ""
        allowed = content_type == "application/pdf" or content_type.startswith("image/")
        if not upload or not allowed or (kind and kind not in Document.Kind.values):
            messages.error(request, "Only PDFs and images can be added.")
        elif upload.size > UPLOAD_LIMIT:
            messages.error(request, "The file is larger than 50 MB.")
        else:
            documents.add(
                upload.read(),
                documents.clean_name(upload.name),
                content_type,
                house=house,
                user=request.user,
                kind=kind,
            )
    return redirect(f"{reverse('house', args=[pk])}#documents")


@login_required
def document_kind(request, pk):
    document = get_object_or_404(Document, pk=pk)
    house = document.house or (document.mail.house if document.mail else None)
    if request.method == "POST" and request.POST.get("kind") in Document.Kind.values:
        document.kind = request.POST["kind"]
        document.save(update_fields=["kind"])
    if not house:
        return redirect("inbox")
    if request.headers.get("HX-Request"):
        return render(request, "nestlog/documents.html", _documents_context(house))
    return redirect(f"{reverse('house', args=[house.pk])}#documents")


def _documents_context(house) -> dict:
    return {"house": house, "documents": documents.for_house(house), "kinds": Document.Kind}


@login_required
def edit_house(request, pk):
    house = get_object_or_404(House, pk=pk)
    form = EditHouseForm(request.POST or None, instance=house)
    if request.method == "POST" and form.is_valid():
        form.save()
        return redirect("house", pk=pk)
    return render(request, "nestlog/edit_house.html", {"house": house, "form": form})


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
    return {
        "waiting_long": bool(
            waiting and timezone.now() - latest.created_at > health.WAIT_BEFORE_EXPLAINING
        ),
        "scheduler": health.scheduler(),
        "analysis": latest,
        "analysis_done": done,
        "analyses_enabled": analyses.analyses_enabled(),
        "analysis_total": sum(a.cost_usd or 0 for a in house.analyses.all()),
        "criteria_changed": bool(
            done
            and profile.changed_at
            and (not done.criteria_as_of or profile.changed_at > done.criteria_as_of)
        ),
    }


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
    html = render_to_string("nestlog/analysis.html", context, request)
    if context["analysis"] and context["analysis"].state not in ("pending", "running"):
        # The last poll: the finished analysis may have changed the estimate as well.
        valuation_context = {"house": house, "oob": True, **valuation.valuation_for(house)}
        html += render_to_string("nestlog/valuation.html", valuation_context, request)
    return HttpResponse(html)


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
def manage(request):
    done = Analysis.objects.filter(state=Analysis.State.DONE)
    now = timezone.localtime()
    this_month = done.filter(created_at__year=now.year, created_at__month=now.month)
    per_month = (
        done.annotate(month=TruncMonth("created_at"))
        .values("month")
        .annotate(count=Count("id"), cost=Sum("cost_usd"))
        .order_by("-month")
    )
    per_house = (
        House.objects.filter(analyses__state=Analysis.State.DONE)
        .annotate(count=Count("analyses"), cost=Sum("analyses__cost_usd"))
        .order_by("-cost", "title")
    )
    context = {
        "this_month": this_month.aggregate(count=Count("id"), cost=Sum("cost_usd")),
        "overall": done.aggregate(count=Count("id"), cost=Sum("cost_usd")),
        "per_month": per_month,
        "per_house": per_house,
        "analyses": Analysis.objects.select_related("house")[:200],
        "scheduler": health.scheduler(),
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


def healthz(request):
    """For the container healthcheck: answers only if the database does."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")
    return JsonResponse({"status": "ok"})
