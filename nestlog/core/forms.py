from django import forms

from nestlog.core.models import House, PricePoint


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


class EditHouseForm(StyledForm, TypedAddressMixin, forms.ModelForm):
    """Everything but the price, which only changes through PriceForm to keep its history."""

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
