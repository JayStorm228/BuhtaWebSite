from django.http import Http404
from django.shortcuts import get_object_or_404, render

from .models import Event, OutingDetails, ScheduleMonth


def schedule_index(request):
    months = ScheduleMonth.objects.filter(
        status=ScheduleMonth.Status.PUBLISHED
    ).order_by("-year", "-month")
    return render(request, "schedule/index.html", {"months": months})


def month_detail(request, year, month):
    if not 1 <= month <= 12:
        raise Http404
    schedule_month = get_object_or_404(
        ScheduleMonth.objects.prefetch_related(
            "days__open_visit_periods",
            "days__events__series",
        ),
        year=year,
        month=month,
        status=ScheduleMonth.Status.PUBLISHED,
    )
    return render(
        request,
        "schedule/month_detail.html",
        {"schedule_month": schedule_month},
    )


def event_detail(request, event_id):
    event = get_object_or_404(
        Event.objects.select_related(
            "schedule_day__schedule_month",
            "series",
        ),
        pk=event_id,
        schedule_day__schedule_month__status=ScheduleMonth.Status.PUBLISHED,
    )
    try:
        outing_details = event.outing_details
    except OutingDetails.DoesNotExist:
        outing_details = None

    return render(
        request,
        "schedule/event_detail.html",
        {"event": event, "outing_details": outing_details},
    )
