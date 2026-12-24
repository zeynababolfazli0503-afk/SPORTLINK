"""URL routing for stored file endpoints (`/api/files/*`)."""

from django.urls import path

from apps.core.file_views import (
    file_access_view,
    file_delete_view,
    file_upload_view,
)

urlpatterns = [
    path("upload/", file_upload_view, name="file-upload"),
    path("<str:file_id>/access/", file_access_view, name="file-access"),
    path("<str:file_id>/", file_delete_view, name="file-delete"),
]
