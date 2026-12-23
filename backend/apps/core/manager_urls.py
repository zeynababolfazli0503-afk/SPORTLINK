"""URL routing for Club Manager endpoints (`/api/manager/*`)."""

from django.urls import path

from apps.core.manager_views import (
    manager_analytics_view,
    manager_change_request_delete_view,
    manager_change_requests_view,
    manager_club_hours_view,
    manager_club_image_delete_view,
    manager_club_image_primary_view,
    manager_club_images_reorder_view,
    manager_club_images_view,
    manager_club_sports_facilities_view,
    manager_club_view,
    manager_history_view,
)

urlpatterns = [
    path("club/", manager_club_view, name="manager-club"),
    path("club/sports-facilities/", manager_club_sports_facilities_view, name="manager-club-sports-facilities"),
    path("club/hours/", manager_club_hours_view, name="manager-club-hours"),
    path("club/images/", manager_club_images_view, name="manager-club-images"),
    path("club/images/reorder/", manager_club_images_reorder_view, name="manager-club-images-reorder"),
    path("club/images/<str:image_id>/primary/", manager_club_image_primary_view, name="manager-club-image-primary"),
    path("club/images/<str:image_id>/", manager_club_image_delete_view, name="manager-club-image-delete"),
    path("club/change-requests/", manager_change_requests_view, name="manager-change-requests"),
    path("club/change-requests/<str:request_id>/", manager_change_request_delete_view, name="manager-change-request-delete"),
    path("club/history/", manager_history_view, name="manager-history"),
    path("club/analytics/", manager_analytics_view, name="manager-analytics"),
]
