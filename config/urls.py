from django.contrib import admin
from django.urls import include, path

from wms.views import HealthView, RootView

urlpatterns = [
    path("", RootView.as_view(), name="root"),
    path("health/", HealthView.as_view(), name="health"),
    path("admin/", admin.site.urls),
    path("api/", include("wms.urls")),
]
