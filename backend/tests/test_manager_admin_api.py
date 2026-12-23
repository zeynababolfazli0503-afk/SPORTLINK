"""Django/DRF integration tests for Club Manager (`/api/manager/*`) and Admin Panel (`/api/panel/*`).

Requires Django, DRF, pytest/unittest runner, and PostgreSQL test database.
"""

from __future__ import annotations

from django.test import TestCase
from rest_framework.test import APIClient


class ManagerAndAdminAuthzIntegrationTests(TestCase):
    def setUp(self) -> None:
        self.client = APIClient()

    def test_unauthenticated_requests_are_rejected(self) -> None:
        for path in (
            "/api/manager/club/",
            "/api/manager/club/analytics/",
            "/api/manager/club/change-requests/",
            "/api/manager/club/history/",
            "/api/panel/summary/",
            "/api/panel/users/",
            "/api/panel/sub-admins/",
            "/api/panel/clubs/",
            "/api/panel/reports/",
            "/api/panel/activity-logs/",
        ):
            res = self.client.get(path)
            self.assertIn(res.status_code, (401, 403), path)
