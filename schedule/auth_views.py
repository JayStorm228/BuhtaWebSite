from django.contrib.auth.views import LoginView
from django.urls import reverse


class RoleAwareLoginView(LoginView):
    """Send coordinators to their workspace and visitors to the public schedule."""

    def get_default_redirect_url(self):
        user = self.request.user
        if user.is_superuser or user.groups.filter(name="coordinators").exists():
            return reverse("coordinator:month_list")
        return reverse("schedule:index")
