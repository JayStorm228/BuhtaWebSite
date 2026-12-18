from django.contrib import admin
from django.contrib.auth.views import LogoutView
from django.urls import include, path

from schedule.auth_views import RoleAwareLoginView

urlpatterns = [
    path("admin/", admin.site.urls),
    path("", include("core.urls")),
    path("schedule/", include("schedule.urls")),
    path("accounts/login/", RoleAwareLoginView.as_view(template_name="registration/login.html"), name="login"),
    path("accounts/logout/", LogoutView.as_view(), name="logout"),
    path("coordinator/", include("schedule.coordinator_urls")),
]
