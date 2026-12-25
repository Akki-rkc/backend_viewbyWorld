import logging
import uuid

from django.conf import settings
from django.http import HttpResponse, JsonResponse
from django.middleware.csrf import get_token
from .api_errors import SERVER_ERROR_DETAIL


logger = logging.getLogger("market.api")


class ApiRequestIdMiddleware:
    """Attach a supportable request ID and ensure uncaught API errors are JSON."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not request.path.startswith("/api/"):
            return self.get_response(request)

        request.request_id = uuid.uuid4().hex
        try:
            response = self.get_response(request)
        except Exception:
            logger.exception(
                "Unhandled API middleware exception request_id=%s method=%s path=%s",
                request.request_id,
                request.method,
                request.path,
            )
            response = JsonResponse({"detail": SERVER_ERROR_DETAIL}, status=500)

        response["X-Request-ID"] = request.request_id
        return response


class ApiCorsMiddleware:
    """Allow credentialed browser requests only from configured frontend origins."""

    def __init__(self, get_response):
        self.get_response = get_response
        self.allowed_origins = {
            origin.strip().rstrip('/')
            for origin in settings.CORS_ALLOWED_ORIGINS
            if origin.strip()
        }

    def __call__(self, request):
        origin = request.headers.get('Origin', '').rstrip('/')
        is_api = request.path.startswith('/api/')
        if is_api and request.method == 'OPTIONS' and origin in self.allowed_origins:
            response = HttpResponse(status=204)
        else:
            response = self.get_response(request)
        if is_api and origin in self.allowed_origins:
            response['Access-Control-Allow-Origin'] = origin
            response['Access-Control-Allow-Credentials'] = 'true'
            response['Access-Control-Allow-Methods'] = 'GET, POST, PATCH, DELETE, OPTIONS'
            response['Access-Control-Allow-Headers'] = 'Content-Type, X-CSRFToken'
            response['Access-Control-Expose-Headers'] = 'X-CSRFToken, X-Request-ID'
            response['Vary'] = ', '.join(filter(None, [response.get('Vary'), 'Origin']))
            response['X-CSRFToken'] = get_token(request)
        return response
