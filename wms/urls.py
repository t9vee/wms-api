from django.urls import path
from rest_framework.routers import SimpleRouter

from . import views

router = SimpleRouter()
router.register("users", views.UserViewSet, basename="user")

urlpatterns = [
    path("auth/login/", views.LoginView.as_view(), name="login"),
    path("auth/logout/", views.LogoutView.as_view(), name="logout"),
    path("auth/me/", views.MeView.as_view(), name="me"),
    path("locations/", views.LocationListView.as_view(), name="locations"),
    path("locations/<str:code>/unload/", views.UnloadView.as_view(), name="unload"),
    path("pallets/load/", views.LoadView.as_view(), name="load"),
    path("shuttle/", views.ShuttleView.as_view(), name="shuttle"),
    path("dashboard/", views.DashboardView.as_view(), name="dashboard"),
    *router.urls,
]
