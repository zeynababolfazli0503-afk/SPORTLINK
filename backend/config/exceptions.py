"""Consistent REST exception handling for SPORTLINK API endpoints."""

from __future__ import annotations

import logging

from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import exception_handler

logger = logging.getLogger(__name__)


def sportlink_exception_handler(exc: Exception, context: dict) -> Response | None:
    response = exception_handler(exc, context)
    if response is None:
        logger.exception("Unhandled API exception", exc_info=exc)
        return Response(
            {
                "detail": "خطای داخلی سرور رخ داد.",
                "status_code": status.HTTP_500_INTERNAL_SERVER_ERROR,
            },
            status=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )

    data = response.data
    if isinstance(data, dict) and "detail" in data and len(data) == 1:
        detail = str(data["detail"])
        errors = None
    elif isinstance(data, dict):
        detail = str(data.get("detail") or "درخواست نامعتبر است.")
        errors = {k: v for k, v in data.items() if k != "detail"} or None
    elif isinstance(data, list):
        detail = str(data[0]) if data else "درخواست نامعتبر است."
        errors = {"non_field_errors": data}
    else:
        detail = str(data)
        errors = None

    payload: dict[str, object] = {
        "detail": detail,
        "status_code": response.status_code,
    }
    if errors is not None:
        payload["errors"] = errors

    response.data = payload
    if response.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR:
        response.data = {
            "detail": "خطای داخلی سرور رخ داد.",
            "status_code": status.HTTP_500_INTERNAL_SERVER_ERROR,
        }
    return response
