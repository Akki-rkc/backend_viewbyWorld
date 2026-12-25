from django.conf import settings
from django.http import HttpResponse
from django.middleware.csrf import get_token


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
            response['Access-Control-Expose-Headers'] = 'X-CSRFToken'
            response['Vary'] = ', '.join(filter(None, [response.get('Vary'), 'Origin']))
            response['X-CSRFToken'] = get_token(request)
        return response
