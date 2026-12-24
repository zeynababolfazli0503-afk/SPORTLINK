"""Root URL routing for SPORTLINK Django API (Phase 1 — Steps 1.1 & 1.2)."""

from django.urls import include, path

from apps.core.user_views import contact_message_create_view
from apps.core.views import (
    catalog_category_list,
    catalog_club_detail,
    catalog_club_list,
    catalog_club_type_list,
    catalog_facility_list,
    catalog_neighborhood_list,
    catalog_sport_detail,
    catalog_sport_list,
    health_check,
)

urlpatterns = [
    path("api/health/", health_check, name="health-check"),
    path("api/catalog/clubs/", catalog_club_list, name="catalog-club-list"),
    path(
        "api/catalog/clubs/<str:identifier>/",
        catalog_club_detail,
        name="catalog-club-detail",
    ),
    path("api/catalog/categories/", catalog_category_list, name="catalog-category-list"),
    path("api/catalog/sports/", catalog_sport_list, name="catalog-sport-list"),
    path(
        "api/catalog/sports/<str:identifier>/",
        catalog_sport_detail,
        name="catalog-sport-detail",
    ),
    path("api/catalog/facilities/", catalog_facility_list, name="catalog-facility-list"),
    path("api/catalog/neighborhoods/", catalog_neighborhood_list, name="catalog-neighborhood-list"),
    path("api/catalog/club-types/", catalog_club_type_list, name="catalog-club-type-list"),
    path("api/user/", include("apps.core.user_urls")),
    path("api/manager/", include("apps.core.manager_urls")),
    path("api/panel/", include("apps.core.admin_urls")),
    path("api/files/", include("apps.core.file_urls")),
    path("api/support/contact/", contact_message_create_view, name="contact-message-create"),
    path("api/auth/", include("apps.accounts.urls")),
]
