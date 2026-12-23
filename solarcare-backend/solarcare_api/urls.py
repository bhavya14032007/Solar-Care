"""Root URL configuration for SolarCare REST API."""

from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path, re_path
from django.views.static import serve

from core.views import RootStatusView, UptimeHealthView

urlpatterns = [
    path("", RootStatusView.as_view(), name="api-root"),
    path("health/", UptimeHealthView.as_view(), name="root-health"),
    path("health", UptimeHealthView.as_view(), name="root-health-noslash"),
    path("admin/", admin.site.urls),
    path("api/v1/", include("core.urls")),
    path("api/v1/", include("solar.urls")),
    path("api/v1/", include("marketplace.urls")),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
elif getattr(settings, "SERVE_LOCAL_MEDIA", False):
    urlpatterns += [
        re_path(r"^media/(?P<path>.*)$", serve, {"document_root": settings.MEDIA_ROOT}),
    ]
