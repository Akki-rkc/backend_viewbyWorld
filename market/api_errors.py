"""Consistent, non-leaking error responses for API requests."""

import logging

from django.http import JsonResponse
from rest_framework.exceptions import exception_handler as drf_exception_handler
from rest_framework.response import Response


logger = logging.getLogger("market.api")
SERVER_ERROR_DETAIL = "The server encountered a problem. Please try again shortly."


def api_exception_handler(exc, context):
    """Keep expected API errors intact and sanitize unexpected server errors."""
    response = drf_exception_handler(exc, context)
    if response is not None and response.status_code < 500:
        return response

    request = context.get("request")
    request_id = getattr(request, "request_id", "unknown")
    method = getattr(request, "method", "unknown")
    path = getattr(request, "path", "unknown")
    logger.error(
        "Unhandled API exception request_id=%s method=%s path=%s",
        request_id,
        method,
        path,
        exc_info=(type(exc), exc, exc.__traceback__),
    )
    return Response({"detail": SERVER_ERROR_DETAIL}, status=500)


def api_not_found(request, exception=None):
    if request.path.startswith("/api/"):
        return JsonResponse({"detail": "API endpoint not found."}, status=404)
    return JsonResponse({"detail": "Page not found."}, status=404)


def api_server_error(request):
    if request.path.startswith("/api/"):
        return JsonResponse({"detail": SERVER_ERROR_DETAIL}, status=500)
    return JsonResponse({"detail": "The server encountered a problem."}, status=500)
