"""URL routing for Admin Panel endpoints (`/api/panel/*`)."""

from django.urls import include, path

from apps.core.admin_views import (
    admin_activity_logs_view,
    admin_analytics_view,
    admin_announcements_view,
    admin_change_request_review_view,
    admin_change_requests_list_view,
    admin_club_status_view,
    admin_clubs_view,
    admin_contact_message_status_view,
    admin_contact_messages_list_view,
    admin_dashboard_summary_view,
    admin_management_request_review_view,
    admin_management_requests_list_view,
    admin_report_review_view,
    admin_reports_list_view,
    admin_settings_view,
    admin_sport_status_view,
    admin_sports_list_view,
    admin_sub_admin_permissions_view,
    admin_sub_admins_list_view,
    admin_user_status_view,
    admin_users_list_view,
)

urlpatterns = [
    path("summary/", admin_dashboard_summary_view, name="panel-summary"),
    path("users/", admin_users_list_view, name="panel-users"),
    path("users/<str:user_id>/status/", admin_user_status_view, name="panel-user-status"),
    path("sub-admins/", admin_sub_admins_list_view, name="panel-sub-admins"),
    path(
        "sub-admins/<str:user_id>/permissions/",
        admin_sub_admin_permissions_view,
        name="panel-sub-admin-permissions",
    ),
    path("clubs/", admin_clubs_view, name="panel-clubs"),
    path("clubs/<str:club_id>/status/", admin_club_status_view, name="panel-club-status"),
    path("sports/", admin_sports_list_view, name="panel-sports"),
    path("sports/<str:sport_id>/status/", admin_sport_status_view, name="panel-sport-status"),
    path("management-requests/", admin_management_requests_list_view, name="panel-management-requests"),
    path(
        "management-requests/<str:request_id>/",
        admin_management_request_review_view,
        name="panel-management-request-review",
    ),
    path("change-requests/", admin_change_requests_list_view, name="panel-change-requests"),
    path(
        "change-requests/<str:request_id>/",
        admin_change_request_review_view,
        name="panel-change-request-review",
    ),
    path("reports/", admin_reports_list_view, name="panel-reports"),
    path("reports/<str:report_id>/", admin_report_review_view, name="panel-report-review"),
    path("contact-messages/", admin_contact_messages_list_view, name="panel-contact-messages"),
    path(
        "contact-messages/<str:message_id>/",
        admin_contact_message_status_view,
        name="panel-contact-message-status",
    ),
    path("announcements/", admin_announcements_view, name="panel-announcements"),
    path("analytics/", admin_analytics_view, name="panel-analytics"),
    path("settings/", admin_settings_view, name="panel-settings"),
    path("activity-logs/", admin_activity_logs_view, name="panel-activity-logs"),
    path("super/", include("apps.core.super_admin_urls")),
]
