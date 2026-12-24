from django.contrib import admin
from django.urls import path, include, re_path
from .frontend import frontend
urlpatterns = [path('admin/',admin.site.urls),path('api/',include('market.urls')),re_path(r'^(?!api/|admin/|media/)(?P<asset>.*)$',frontend)]
