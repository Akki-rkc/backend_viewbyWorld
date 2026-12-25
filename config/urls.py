from django.contrib import admin
from django.urls import path, include, re_path
from .frontend import frontend
from .health import healthz
urlpatterns = [path('healthz',healthz),path('admin/',admin.site.urls),path('api/',include('market.urls')),re_path(r'^(?!api/|admin/|media/|healthz$)(?P<asset>.*)$',frontend)]

handler404 = 'market.api_errors.api_not_found'
handler500 = 'market.api_errors.api_server_error'
