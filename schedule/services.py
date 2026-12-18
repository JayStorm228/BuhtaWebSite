import calendar
from contextlib import contextmanager
from datetime import date

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from .models import (
    Event,
    OutingDetails,
    ScheduleDay,
    ScheduleMonth,
    ScheduleRevision,
)


def create_month_draft(year: int, month: int) -> ScheduleMonth:
    """Create a draft month with one empty ScheduleDay for every date."""
    with transaction.atomic():
        schedule_month = ScheduleMonth.objects.create(year=year, month=month)
        day_count = calendar.monthrange(year, month)[1]
        ScheduleDay.objects.bulk_create(
            [
                ScheduleDay(
                    schedule_month=schedule_month,
                    date=date(year, month, day_number),
                )
                for day_number in range(1, day_count + 1)
            ]
        )
    return schedule_month


def validate_month_for_publication(schedule_month: ScheduleMonth) -> None:
    """Raise ValidationError if the month is not ready for publication."""
    days = list(
        schedule_month.days.prefetch_related(
            "open_visit_periods",
            "events__outing_details",
        ).order_by("date")
    )
    expected_dates = {
        date(schedule_month.year, schedule_month.month, day_number)
        for day_number in range(
            1, calendar.monthrange(schedule_month.year, schedule_month.month)[1] + 1
        )
    }
    actual_dates = {day.date for day in days}
    errors = []

    for missing_date in sorted(expected_dates - actual_dates):
        errors.append(f"{missing_date:%d.%m.%Y}: день не создан.")

    for extra_date in sorted(actual_dates - expected_dates):
        errors.append(f"{extra_date:%d.%m.%Y}: дата не относится к месяцу.")

    for day in days:
        periods = list(day.open_visit_periods.all())
        events = list(day.events.all())
        if day.is_day_off and (periods or events):
            errors.append(
                f"{day.date:%d.%m.%Y}: выходной не может содержать СП или мероприятия."
            )
        elif not day.is_day_off and not periods and not events:
            errors.append(
                f"{day.date:%d.%m.%Y}: добавьте СП, мероприятие или отметьте выходной."
            )

        for event in events:
            if event.event_type == Event.Type.OUTING:
                try:
                    outing = event.outing_details
                except OutingDetails.DoesNotExist:
                    errors.append(
                        f"{day.date:%d.%m.%Y}: для выезда «{event.title}» "
                        "не заполнены обязательные сведения."
                    )
                else:
                    required_text = {
                        "место встречи": outing.meetup_place,
                        "место проведения": outing.venue,
                        "маршрут": outing.route,
                    }
                    for label, value in required_text.items():
                        if not value.strip():
                            errors.append(
                                f"{day.date:%d.%m.%Y}: у выезда «{event.title}» "
                                f"не заполнено поле «{label}»."
                            )
            else:
                try:
                    event.outing_details
                except OutingDetails.DoesNotExist:
                    pass
                else:
                    errors.append(
                        f"{day.date:%d.%m.%Y}: обычное мероприятие «{event.title}» "
                        "не должно содержать сведения о выезде."
                    )

    if errors:
        raise ValidationError(errors)


def serialize_month(schedule_month: ScheduleMonth) -> dict:
    """Return a stable, complete snapshot of the month and its activities."""
    days_data = []
    days = schedule_month.days.prefetch_related(
        "open_visit_periods",
        "events__outing_details",
        "events__series",
    ).order_by("date")

    for day in days:
        events_data = []
        for event in day.events.all().order_by("starts_at", "pk"):
            event_data = {
                "id": event.pk,
                "title": event.title,
                "type": event.event_type,
                "starts_at": event.starts_at.isoformat(),
                "capacity": event.capacity,
                "organizer": event.organizer,
                "status": event.status,
                "cancellation_reason": event.cancellation_reason,
                "actual_participants_count": event.actual_participants_count,
                "series": event.series.title if event.series_id else None,
                "series_note": event.series_note,
            }
            if event.event_type == Event.Type.OUTING:
                try:
                    outing = event.outing_details
                except OutingDetails.DoesNotExist:
                    event_data["outing"] = None
                else:
                    event_data["outing"] = {
                        "meetup_time": outing.meetup_time.isoformat(),
                        "meetup_place": outing.meetup_place,
                        "venue": outing.venue,
                        "route": outing.route,
                    }
            events_data.append(event_data)

        days_data.append(
            {
                "date": day.date.isoformat(),
                "is_day_off": day.is_day_off,
                "open_visit_periods": [
                    {
                        "starts_at": period.starts_at.isoformat(),
                        "ends_at": period.ends_at.isoformat(),
                    }
                    for period in day.open_visit_periods.all()
                ],
                "events": events_data,
            }
        )

    return {
        "year": schedule_month.year,
        "month": schedule_month.month,
        "days": days_data,
    }


def _create_revision(schedule_month, author, reason=""):
    latest = schedule_month.revisions.order_by("-revision_number").first()
    revision_number = latest.revision_number + 1 if latest else 1
    author_label = author.get_username() if author and author.is_authenticated else "Система"
    return ScheduleRevision.objects.create(
        schedule_month=schedule_month,
        revision_number=revision_number,
        snapshot=serialize_month(schedule_month),
        author=author if author and author.is_authenticated else None,
        author_label=author_label[:150],
        reason=reason,
    )


@transaction.atomic
def publish_month(schedule_month_id: int, author) -> ScheduleRevision:
    """Publish a complete draft and create its immutable first revision."""
    schedule_month = ScheduleMonth.objects.select_for_update().get(pk=schedule_month_id)
    if schedule_month.status != ScheduleMonth.Status.DRAFT:
        raise ValidationError("Опубликовать можно только черновик месяца.")

    validate_month_for_publication(schedule_month)
    schedule_month.status = ScheduleMonth.Status.PUBLISHED
    schedule_month.published_at = timezone.now()
    schedule_month.save(update_fields=("status", "published_at", "updated_at"))
    return _create_revision(schedule_month, author)


@contextmanager
def edit_published_month(schedule_month_id: int, author, reason=""):
    """Lock a published month and create a revision if its snapshot changes.

    All writes to the month, its days, periods, and events must happen inside
    this context manager so the data change and history row commit together.
    """
    with transaction.atomic():
        schedule_month = ScheduleMonth.objects.select_for_update().get(
            pk=schedule_month_id
        )
        if schedule_month.status != ScheduleMonth.Status.PUBLISHED:
            raise ValidationError("Изменять через этот сценарий можно только опубликованный месяц.")

        previous_snapshot = serialize_month(schedule_month)
        yield schedule_month
        # A published month must remain complete and internally consistent
        # after every committed edit.
        validate_month_for_publication(schedule_month)
        current_snapshot = serialize_month(schedule_month)
        if current_snapshot != previous_snapshot:
            _create_revision(schedule_month, author, reason)
