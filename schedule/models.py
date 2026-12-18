import calendar
from datetime import date

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q


class ScheduleMonth(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "Черновик"
        PUBLISHED = "published", "Опубликовано"

    year = models.PositiveSmallIntegerField()
    month = models.PositiveSmallIntegerField()
    status = models.CharField(
        max_length=12,
        choices=Status.choices,
        default=Status.DRAFT,
    )
    published_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("year", "month")
        constraints = [
            models.UniqueConstraint(
                fields=("year", "month"),
                name="unique_schedule_month",
            ),
            models.CheckConstraint(
                condition=Q(month__gte=1, month__lte=12),
                name="schedule_month_between_1_and_12",
            ),
            models.CheckConstraint(
                condition=Q(year__gte=2000),
                name="schedule_year_from_2000",
            ),
            models.CheckConstraint(
                condition=(
                    Q(status="draft", published_at__isnull=True)
                    | Q(status="published", published_at__isnull=False)
                ),
                name="schedule_publication_timestamp_matches_status",
            ),
        ]

    def clean(self):
        super().clean()
        if not 1 <= self.month <= 12:
            raise ValidationError({"month": "Месяц должен быть от 1 до 12."})
        if self.year < 2000:
            raise ValidationError({"year": "Год должен быть не ранее 2000."})

    @property
    def days_in_month(self):
        return calendar.monthrange(self.year, self.month)[1]

    def __str__(self):
        return f"{self.year:04d}-{self.month:02d}"


class ScheduleDay(models.Model):
    schedule_month = models.ForeignKey(
        ScheduleMonth,
        on_delete=models.CASCADE,
        related_name="days",
    )
    date = models.DateField()
    is_day_off = models.BooleanField(default=False)

    class Meta:
        ordering = ("date",)
        constraints = [
            models.UniqueConstraint(
                fields=("schedule_month", "date"),
                name="unique_day_in_schedule_month",
            ),
        ]

    def clean(self):
        super().clean()
        if self.schedule_month_id and self.date:
            month = self.schedule_month
            if (self.date.year, self.date.month) != (month.year, month.month):
                raise ValidationError(
                    {"date": "Дата должна относиться к месяцу расписания."}
                )

    def __str__(self):
        return self.date.isoformat()


class OpenVisitPeriod(models.Model):
    schedule_day = models.ForeignKey(
        ScheduleDay,
        on_delete=models.CASCADE,
        related_name="open_visit_periods",
    )
    starts_at = models.TimeField()
    ends_at = models.TimeField()

    class Meta:
        ordering = ("starts_at",)
        constraints = [
            models.CheckConstraint(
                condition=Q(ends_at__gt=F("starts_at")),
                name="open_visit_period_end_after_start",
            ),
        ]

    def clean(self):
        super().clean()
        if self.starts_at and self.ends_at and self.ends_at <= self.starts_at:
            raise ValidationError(
                {"ends_at": "Время окончания должно быть позже времени начала."}
            )

    def __str__(self):
        return f"{self.starts_at:%H:%M}–{self.ends_at:%H:%M}"


class EventSeries(models.Model):
    title = models.CharField(max_length=200)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("title",)

    def __str__(self):
        return self.title


class Event(models.Model):
    class Type(models.TextChoices):
        REGULAR = "regular", "Обычное"
        OUTING = "outing", "Выездное"

    class Status(models.TextChoices):
        PLANNED = "planned", "Запланировано"
        COMPLETED = "completed", "Проведено"
        CANCELLED = "cancelled", "Отменено"

    schedule_day = models.ForeignKey(
        ScheduleDay,
        on_delete=models.CASCADE,
        related_name="events",
    )
    title = models.CharField(max_length=200)
    event_type = models.CharField(
        max_length=10,
        choices=Type.choices,
        default=Type.REGULAR,
    )
    starts_at = models.TimeField()
    # NULL means unlimited capacity; zero is never used as a special value.
    capacity = models.PositiveIntegerField(null=True, blank=True)
    organizer = models.CharField(max_length=200, blank=True)
    status = models.CharField(
        max_length=10,
        choices=Status.choices,
        default=Status.PLANNED,
    )
    cancellation_reason = models.TextField(blank=True)
    actual_participants_count = models.PositiveIntegerField(null=True, blank=True)
    series = models.ForeignKey(
        EventSeries,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="events",
    )
    series_note = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("starts_at", "pk")
        constraints = [
            models.UniqueConstraint(
                fields=("schedule_day",),
                condition=Q(event_type="outing"),
                name="one_outing_per_schedule_day",
            ),
            models.CheckConstraint(
                condition=Q(capacity__isnull=True) | Q(capacity__gte=1),
                name="event_capacity_null_or_positive",
            ),
            models.CheckConstraint(
                condition=(
                    Q(status="completed", actual_participants_count__isnull=False)
                    | (
                        ~Q(status="completed")
                        & Q(actual_participants_count__isnull=True)
                    )
                ),
                name="event_completion_requires_actual_count",
            ),
        ]

    def clean(self):
        super().clean()
        errors = {}
        if self.capacity is not None and self.capacity < 1:
            errors["capacity"] = "Вместимость должна быть положительным числом."
        if self.status == self.Status.COMPLETED:
            if self.actual_participants_count is None:
                errors["actual_participants_count"] = (
                    "Для проведённого мероприятия укажите фактическое "
                    "количество участников."
                )
        elif self.actual_participants_count is not None:
            errors["actual_participants_count"] = (
                "Фактическое количество указывается только для проведённого "
                "мероприятия."
            )
        if self.schedule_day_id and self.schedule_day.is_day_off:
            errors["schedule_day"] = "В выходной день нельзя запланировать мероприятие."
        if errors:
            raise ValidationError(errors)

    def __str__(self):
        return self.title


class OutingDetails(models.Model):
    event = models.OneToOneField(
        Event,
        on_delete=models.CASCADE,
        related_name="outing_details",
    )
    meetup_time = models.TimeField()
    meetup_place = models.CharField(max_length=300)
    venue = models.CharField(max_length=300)
    route = models.TextField()

    def clean(self):
        super().clean()
        if self.event_id and self.event.event_type != Event.Type.OUTING:
            raise ValidationError(
                {"event": "Дополнительные сведения можно задать только для выезда."}
            )

    def __str__(self):
        return f"Выезд: {self.event}"


class ScheduleRevision(models.Model):
    schedule_month = models.ForeignKey(
        ScheduleMonth,
        on_delete=models.CASCADE,
        related_name="revisions",
    )
    revision_number = models.PositiveIntegerField()
    snapshot = models.JSONField()
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="schedule_revisions",
    )
    author_label = models.CharField(max_length=150)
    reason = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-revision_number",)
        constraints = [
            models.UniqueConstraint(
                fields=("schedule_month", "revision_number"),
                name="unique_schedule_revision_number",
            ),
        ]

    def save(self, *args, **kwargs):
        if self.pk and ScheduleRevision.objects.filter(pk=self.pk).exists():
            raise ValidationError("Сохранённые версии расписания нельзя изменять.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Сохранённые версии расписания нельзя удалять.")

    def __str__(self):
        return f"{self.schedule_month} · версия {self.revision_number}"
