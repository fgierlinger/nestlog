from django import forms

from nestlog.core.listings import willhaben_listing_id
from nestlog.core.models import Entry, House, LandPrice, Listing, PricePoint, SearchProfile


class StyledForm:
    """Gives every widget the app's input style."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs.setdefault("class", "input")


class TypedAddressMixin:
    """An address typed by hand counts as exact."""

    def save(self, commit=True):
        if "address" in self.changed_data:
            self.instance.address_precision = House.Precision.EXACT if self.instance.address else ""
        return super().save(commit)


class AddHouseForm(StyledForm, TypedAddressMixin, forms.ModelForm):
    listing_url = forms.URLField(label="Listing URL", required=False, assume_scheme="https")
    price = forms.IntegerField(label="Asking price (€)", required=False, min_value=0)

    class Meta:
        model = House
        fields = ["title", "address", "price", "living_area", "plot_area", "rooms", "notes"]
        widgets = {"notes": forms.Textarea(attrs={"rows": 3})}


class PriceForm(StyledForm, forms.ModelForm):
    class Meta:
        model = PricePoint
        fields = ["price", "date"]
        widgets = {"date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")}


def municipality_label(row) -> str:
    return f"{row.municipality} ({row.district}, {row.province})"


class EditHouseForm(StyledForm, TypedAddressMixin, forms.ModelForm):
    """Everything but the price, which only changes through PriceForm to keep its history."""

    municipality = forms.CharField(
        label="Municipality (for the land price)",
        required=False,
        help_text="Only needed when no willhaben listing says where the house is.",
        widget=forms.TextInput(attrs={"list": "municipalities", "autocomplete": "off"}),
    )
    listing_url = forms.URLField(
        label="willhaben link",
        required=False,
        assume_scheme="https",
        help_text="Paste a willhaben link to follow its listing; a new link is read at once.",
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        listing = self.instance.willhaben_listing if self.instance.pk else None
        self.fields["listing_url"].initial = listing.url if listing else ""
        self.choices = {
            municipality_label(row): row.municipality_code
            for row in LandPrice.objects.exclude(municipality_code="").order_by("municipality")
        }
        code = self.instance.municipality_code
        current = next((label for label, c in self.choices.items() if c == code), "")
        self.fields["municipality"].initial = current

    def clean_listing_url(self):
        url = self.cleaned_data["listing_url"].strip()
        if not url:
            return ""
        listing_id = willhaben_listing_id(url)
        if not listing_id:
            raise forms.ValidationError("Paste the link of a willhaben listing.")
        taken = (
            Listing.objects.filter(willhaben_id=listing_id)
            .exclude(house=self.instance)
            .select_related("house")
            .first()
        )
        if taken:
            raise forms.ValidationError(f"This listing already belongs to {taken.house.title}.")
        return url

    def clean_municipality(self):
        label = self.cleaned_data["municipality"].strip()
        if label and label not in self.choices:
            raise forms.ValidationError("Pick a municipality from the list.")
        return label

    def save(self, commit=True):
        label = self.cleaned_data.get("municipality", "")
        self.instance.municipality_code = self.choices.get(label, "")
        return super().save(commit)

    class Meta:
        model = House
        fields = [
            "title",
            "address",
            "living_area",
            "plot_area",
            "rooms",
            "year_built",
            "heating",
            "hwb",
            "contact_company",
            "contact_person",
            "contact_phone",
            "contact_email",
            "notes",
        ]
        widgets = {"notes": forms.Textarea(attrs={"rows": 3})}


class PhotoForm(forms.ModelForm):
    class Meta:
        model = House
        fields = ["photo"]
        labels = {"photo": "Choose a photo"}
        widgets = {"photo": forms.FileInput(attrs={"accept": "image/*", "class": "input"})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["photo"].required = True


class PasteLinkForm(StyledForm, forms.Form):
    url = forms.URLField(label="willhaben link", max_length=500, assume_scheme="https")

    def clean_url(self):
        url = self.cleaned_data["url"]
        if not willhaben_listing_id(url):
            raise forms.ValidationError(
                "Only willhaben links can be read. Enter other houses by hand below."
            )
        return url


class SearchProfileForm(StyledForm, forms.ModelForm):
    class Meta:
        model = SearchProfile
        fields = [
            "max_price",
            "comfortable_price",
            "financing",
            "region",
            "commute",
            "must_haves",
            "nice_to_haves",
            "deal_breakers",
        ]
        widgets = {
            name: forms.Textarea(attrs={"rows": 2})
            for name in fields
            if name not in ("max_price", "comfortable_price")
        }

    def clean(self):
        data = super().clean()
        top, comfortable = data.get("max_price"), data.get("comfortable_price")
        if top is not None and comfortable is not None and comfortable > top:
            self.add_error(
                "comfortable_price", "The comfortable price cannot be above the maximum."
            )
        return data


class EntryForm(StyledForm, forms.ModelForm):
    """A call, viewing or note; photos come as files next to it."""

    class Meta:
        model = Entry
        fields = ["kind", "house", "at", "with_whom", "text"]
        widgets = {
            "kind": forms.RadioSelect,
            "at": forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"),
            "text": forms.Textarea(attrs={"rows": 6}),
        }
        labels = {"with_whom": "With / who was there"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        current = self.instance.house_id or self.initial.get("house")
        open_houses = House.objects.exclude(status__in=[House.Status.REJECTED, House.Status.BOUGHT])
        self.fields["house"].queryset = (
            open_houses | House.objects.filter(pk=current) if current else open_houses
        ).order_by("title")
        self.fields["house"].empty_label = "Choose a house…"
        self.fields["kind"].widget.attrs["class"] = "seg-radio"
