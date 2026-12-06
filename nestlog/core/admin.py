from django.contrib import admin

from nestlog.core.models import Analysis, House, Listing, PricePoint


class ListingInline(admin.TabularInline):
    model = Listing
    extra = 0


class PricePointInline(admin.TabularInline):
    model = PricePoint
    extra = 0


@admin.register(House)
class HouseAdmin(admin.ModelAdmin):
    list_display = ["title", "address", "status", "created_at"]
    list_filter = ["status"]
    search_fields = ["title", "address", "notes", "listings__willhaben_id"]
    inlines = [ListingInline, PricePointInline]


@admin.register(Analysis)
class AnalysisAdmin(admin.ModelAdmin):
    list_display = ["house", "version", "state", "trigger", "model", "cost_usd", "created_at"]
    list_filter = ["state", "trigger", "model"]
    readonly_fields = ["created_at", "finished_at"]
