"""Django/DRF unit tests for catalog reference endpoints (requires Django + pytest)."""

from __future__ import annotations

from unittest import mock

import pytest
from rest_framework.test import APIClient

from apps.core.catalog import InvalidIdentifier, InvalidQueryParameter


@pytest.fixture()
def api_client() -> APIClient:
    return APIClient()


def test_catalog_categories_returns_list(api_client: APIClient) -> None:
    sample = [
        {
            "id": "aquatics",
            "name": "آبی",
            "slug": "aquatics",
            "description": "ورزش‌های آبی",
            "image_url": "/img.jpg",
            "display_order": 1,
            "sports_count": 5,
        }
    ]
    with mock.patch("apps.core.views.fetch_sports_categories", return_value=sample):
        response = api_client.get("/api/catalog/categories/")
    assert response.status_code == 200
    assert response.data == {"count": 1, "results": sample}


def test_catalog_sports_list_and_invalid_param(api_client: APIClient) -> None:
    with mock.patch("apps.core.views.fetch_sports", return_value=[{"id": "swimming", "name": "شنا"}]):
        response = api_client.get("/api/catalog/sports/?category=aquatics&q=شن")
    assert response.status_code == 200
    assert response.data["count"] == 1

    with mock.patch(
        "apps.core.views.fetch_sports",
        side_effect=InvalidQueryParameter("category", "too long"),
    ):
        bad = api_client.get("/api/catalog/sports/?category=invalid")
    assert bad.status_code == 400
    assert bad.data["code"] == "invalid_query_parameter"


def test_catalog_sport_detail_states(api_client: APIClient) -> None:
    with mock.patch("apps.core.views.fetch_sport", return_value={"id": "swimming", "name": "شنا"}):
        ok = api_client.get("/api/catalog/sports/swimming/")
    assert ok.status_code == 200
    assert ok.data["id"] == "swimming"

    with mock.patch("apps.core.views.fetch_sport", return_value=None):
        missing = api_client.get("/api/catalog/sports/unknown/")
    assert missing.status_code == 404
    assert missing.data["code"] == "not_found"

    with mock.patch(
        "apps.core.views.fetch_sport",
        side_effect=InvalidIdentifier("identifier", "too long"),
    ):
        invalid = api_client.get("/api/catalog/sports/bad/")
    assert invalid.status_code == 400
    assert invalid.data["code"] == "invalid_identifier"


def test_catalog_facilities_neighborhoods_and_club_types(api_client: APIClient) -> None:
    with mock.patch("apps.core.views.fetch_facilities", return_value=[{"id": "parking", "name": "پارکینگ"}]):
        fac = api_client.get("/api/catalog/facilities/")
    assert fac.status_code == 200
    assert fac.data["count"] == 1

    with mock.patch("apps.core.views.fetch_neighborhoods", return_value=[{"id": 1, "name": "سجاد"}]):
        hood = api_client.get("/api/catalog/neighborhoods/?city=mashhad")
    assert hood.status_code == 200
    assert hood.data["count"] == 1

    with mock.patch("apps.core.views.fetch_club_types", return_value=[{"id": 1, "name": "مجموعه آبی"}]):
        ctype = api_client.get("/api/catalog/club-types/?city=mashhad")
    assert ctype.status_code == 200
    assert ctype.data["count"] == 1
