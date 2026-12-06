import mimetypes

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import connection
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from nestlog.core.forms import AddHouseForm, EditHouseForm, PasteLinkForm, PhotoForm, PriceForm
from nestlog.core.listing_check import update_from_listing
from nestlog.core.listings import title_from_url, willhaben_listing_id
from nestlog.core.models import House, Listing, PricePoint


@login_required
def houses(request):
    return render(request, "nestlog/houses.html", {"houses": House.objects.all()})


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
    house = House.objects.create(title=title_from_url(url))
    listing = house.listings.create(url=url, willhaben_id=listing_id)
    update_from_listing(listing, timezone.localdate())
    snapshot = listing.latest_snapshot
    if snapshot and snapshot.title:
        house.title = snapshot.title[: House._meta.get_field("title").max_length]
        house.save(update_fields=["title"])
    return redirect("house", pk=house.pk)


def _house_page(request, house, price_form=None, photo_form=None):
    context = {
        "house": house,
        "price_form": price_form or PriceForm(initial={"date": timezone.localdate()}),
        "photo_form": photo_form or PhotoForm(),
    }
    return render(request, "nestlog/house.html", context)


@login_required
def house_detail(request, pk):
    return _house_page(request, get_object_or_404(House, pk=pk))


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


def healthz(request):
    """For the container healthcheck: answers only if the database does."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")
    return JsonResponse({"status": "ok"})
