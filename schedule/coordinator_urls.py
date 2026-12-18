from django.urls import path

from . import coordinator_views

app_name = "coordinator"

urlpatterns = [
    path("schedule/", coordinator_views.month_list, name="month_list"),
    path("schedule/<int:month_id>/", coordinator_views.month_detail, name="month_detail"),
    path("schedule/<int:month_id>/history/", coordinator_views.month_history, name="month_history"),
    path("events/<int:event_id>/edit/", coordinator_views.event_edit, name="event_edit"),
    path("events/<int:event_id>/delete/", coordinator_views.event_delete, name="event_delete"),
    path("periods/<int:period_id>/delete/", coordinator_views.period_delete, name="period_delete"),
]
