from django.urls import path

from . import views

app_name = "schedule"

urlpatterns = [
    path("", views.schedule_index, name="index"),
    path("<int:year>/<int:month>/", views.month_detail, name="month_detail"),
    path("events/<int:event_id>/", views.event_detail, name="event_detail"),
]
