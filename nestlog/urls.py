from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import path

from nestlog.core import views

urlpatterns = [
    path("", views.houses, name="houses"),
    path("criteria/", views.criteria, name="criteria"),
    path("manage/", views.manage, name="manage"),
    path("activity/", views.activity_page, name="activity"),
    path("auctions/", views.auctions_page, name="auctions"),
    path("auctions/<int:pk>/photo/", views.auction_photo, name="auction_photo"),
    path("auctions/<int:pk>/watch/", views.watch_auction, name="watch_auction"),
    path("auctions/<int:pk>/dismiss/", views.dismiss_auction, name="dismiss_auction"),
    path("auctions/<int:pk>/undo/", views.undo_auction, name="undo_auction"),
    path("inbox/", views.inbox, name="inbox"),
    path("mails/<int:pk>/assign/", views.assign_mail, name="assign_mail"),
    path("mails/<int:pk>/house/", views.house_from_mail, name="house_from_mail"),
    path("mails/<int:pk>/unassign/", views.unassign_mail, name="unassign_mail"),
    path("houses/<int:pk>/documents/", views.add_document, name="add_document"),
    path("documents/<int:pk>/", views.document_file, name="document_file"),
    path("entries/new/", views.new_entry, name="new_entry"),
    path("entries/<int:pk>/edit/", views.edit_entry, name="edit_entry"),
    path("entries/<int:pk>/delete/", views.delete_entry, name="delete_entry"),
    path("entries/photos/<int:pk>/", views.entry_photo, name="entry_photo"),
    path("houses/new/", views.add_house, name="add_house"),
    path("houses/new/link/", views.add_from_link, name="add_from_link"),
    path("houses/<int:pk>/", views.house_detail, name="house"),
    path("houses/<int:pk>/edit/", views.edit_house, name="edit_house"),
    path("houses/<int:pk>/address/", views.house_address, name="house_address"),
    path("houses/<int:pk>/prices/", views.add_price, name="add_price"),
    path("houses/<int:pk>/photo/", views.house_photo, name="house_photo"),
    path("houses/<int:pk>/status/", views.change_status, name="change_status"),
    path("houses/<int:pk>/reopen/", views.reopen, name="reopen"),
    path("houses/<int:pk>/vote/", views.vote, name="vote"),
    path("houses/<int:pk>/analyse/", views.request_analysis, name="request_analysis"),
    path("houses/<int:pk>/analysis/", views.analysis_panel, name="analysis_panel"),
    path("houses/<int:pk>/valuation/", views.valuation_override, name="valuation_override"),
    path(
        "houses/<int:pk>/listing-photos/<int:position>/",
        views.listing_photo,
        name="listing_photo",
    ),
    path("login/", auth_views.LoginView.as_view(), name="login"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("admin/", admin.site.urls),
    path("healthz", views.healthz, name="healthz"),
]
