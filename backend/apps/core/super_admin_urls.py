"""URL routing for Super Admin Panel endpoints (`/api/panel/super/*`)."""

from django.urls import path

from apps.core.super_admin_views import (
    super_activity_logs_view,
    super_categories_view,
    super_category_detail_view,
    super_club_detail_view,
    super_club_type_detail_view,
    super_club_types_view,
    super_clubs_list_view,
    super_facilities_view,
    super_facility_detail_view,
    super_manager_assign_view,
    super_manager_revoke_view,
    super_managers_list_view,
    super_neighborhood_detail_view,
    super_neighborhoods_view,
    super_overview_view,
    super_sport_detail_view,
    super_sports_create_view,
    super_user_detail_view,
)

urlpatterns = [
    path("overview/", super_overview_view, name="super-overview"),
    path("clubs/", super_clubs_list_view, name="super-clubs"),
    path("clubs/<str:club_id>/", super_club_detail_view, name="super-club-detail"),
    path("users/<str:user_id>/", super_user_detail_view, name="super-user-detail"),
    path("managers/", super_managers_list_view, name="super-managers"),
    path("managers/assign/", super_manager_assign_view, name="super-manager-assign"),
    path("managers/revoke/", super_manager_revoke_view, name="super-manager-revoke"),
    path("categories/", super_categories_view, name="super-categories"),
    path("categories/<str:category_id>/", super_category_detail_view, name="super-category-detail"),
    path("sports/", super_sports_create_view, name="super-sports-create"),
    path("sports/<str:sport_id>/", super_sport_detail_view, name="super-sport-detail"),
    path("club-types/", super_club_types_view, name="super-club-types"),
    path("club-types/<str:type_id>/", super_club_type_detail_view, name="super-club-type-detail"),
    path("neighborhoods/", super_neighborhoods_view, name="super-neighborhoods"),
    path("neighborhoods/<str:neighborhood_id>/", super_neighborhood_detail_view, name="super-neighborhood-detail"),
    path("facilities/", super_facilities_view, name="super-facilities"),
    path("facilities/<str:facility_id>/", super_facility_detail_view, name="super-facility-detail"),
    path("activity-logs/", super_activity_logs_view, name="super-activity-logs"),
]
