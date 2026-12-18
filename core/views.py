from django.shortcuts import render


def home(request):
    """Render the initial public landing page."""
    return render(request, "core/home.html")
