"""Root URL routing for SPORTLINK Django API (Phase 1 — Steps 1.1 & 1.2)."""

from django.urls import include, path

from apps.core.views import catalog_club_detail, catalog_club_list, health_check

urlpatterns = [
    path("api/health/", health_check, name="health-check"),
    path("api/catalog/clubs/", catalog_club_list, name="catalog-club-list"),
    path(
        "api/catalog/clubs/<str:identifier>/",
        catalog_club_detail,
        name="catalog-club-detail",
    ),
    path("api/auth/", include("apps.accounts.urls")),
]
