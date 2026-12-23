"""Django/DRF API tests for user features (run with pytest when Django & PostgreSQL are installed)."""

from __future__ import annotations

import pytest
from rest_framework.test import APIClient


pytestmark = pytest.mark.django_db


def test_guest_rejected_from_all_private_user_endpoints() -> None:
    client = APIClient()
    endpoints = [
        ("get", "/api/user/profile/"),
        ("get", "/api/user/profile/export/"),
        ("get", "/api/user/favorites/"),
        ("get", "/api/user/compare/"),
        ("get", "/api/user/notifications/"),
        ("get", "/api/user/reports/"),
        ("get", "/api/user/management-requests/"),
    ]
    for method, url in endpoints:
        response = getattr(client, method)(url)
        assert response.status_code in {401, 403}, f"{method.upper()} {url} -> {response.status_code}"


def test_contact_message_allows_guest_and_validates_payload() -> None:
    client = APIClient(enforce_csrf_checks=False)
    bad = client.post(
        "/api/support/contact/",
        {"sender_name": "a", "sender_email": "nope", "subject": "x", "message": "short"},
        format="json",
    )
    assert bad.status_code == 400

    ok = client.post(
        "/api/support/contact/",
        {
            "sender_name": "مهمان تستی",
            "sender_email": "guest@example.com",
            "subject": "سؤال عمومی",
            "message": "این یک پیام آزمایشی برای بررسی فرم تماس است.",
        },
        format="json",
    )
    assert ok.status_code == 201
    assert ok.json()["status"] == "new"
