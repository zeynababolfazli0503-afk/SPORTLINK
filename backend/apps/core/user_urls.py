"""URL routes for `/api/user/` (authenticated user features)."""

from django.urls import path

from apps.core.user_views import (
    user_avatar_view,
    user_club_registrations_view,
    user_compare_remove_view,
    user_compare_view,
    user_favorite_club_add_view,
    user_favorite_club_remove_view,
    user_favorite_sport_add_view,
    user_favorite_sport_remove_view,
    user_favorites_view,
    user_management_requests_view,
    user_notification_delete_view,
    user_notification_read_all_view,
    user_notification_read_view,
    user_notifications_view,
    user_profile_export_view,
    user_profile_view,
    user_reports_view,
)

urlpatterns = [
    path("profile/", user_profile_view, name="user-profile"),
    path("profile/avatar/", user_avatar_view, name="user-avatar"),
    path("profile/export/", user_profile_export_view, name="user-profile-export"),
    path("favorites/", user_favorites_view, name="user-favorites"),
    path("favorites/clubs/", user_favorite_club_add_view, name="user-favorite-club-add"),
    path(
        "favorites/clubs/<str:identifier>/",
        user_favorite_club_remove_view,
        name="user-favorite-club-remove",
    ),
    path("favorites/sports/", user_favorite_sport_add_view, name="user-favorite-sport-add"),
    path(
        "favorites/sports/<str:identifier>/",
        user_favorite_sport_remove_view,
        name="user-favorite-sport-remove",
    ),
    path("compare/", user_compare_view, name="user-compare"),
    path("compare/<str:identifier>/", user_compare_remove_view, name="user-compare-remove"),
    path("notifications/", user_notifications_view, name="user-notifications"),
    path(
        "notifications/read-all/",
        user_notification_read_all_view,
        name="user-notification-read-all",
    ),
    path(
        "notifications/<str:notification_id>/read/",
        user_notification_read_view,
        name="user-notification-read",
    ),
    path(
        "notifications/<str:notification_id>/",
        user_notification_delete_view,
        name="user-notification-delete",
    ),
    path("reports/", user_reports_view, name="user-reports"),
    path(
        "management-requests/",
        user_management_requests_view,
        name="user-management-requests",
    ),
    path(
        "club-registrations/",
        user_club_registrations_view,
        name="user-club-registrations",
    ),
]
