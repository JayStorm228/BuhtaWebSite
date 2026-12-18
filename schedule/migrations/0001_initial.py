# Generated manually for the initial scheduling domain.
from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    initial = True

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="EventSeries",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("title", models.CharField(max_length=200)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={"ordering": ("title",)},
        ),
        migrations.CreateModel(
            name="ScheduleMonth",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("year", models.PositiveSmallIntegerField()),
                ("month", models.PositiveSmallIntegerField()),
                ("status", models.CharField(choices=[("draft", "Черновик"), ("published", "Опубликовано")], default="draft", max_length=12)),
                ("published_at", models.DateTimeField(blank=True, null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={
                "ordering": ("year", "month"),
                "constraints": [
                    models.UniqueConstraint(fields=("year", "month"), name="unique_schedule_month"),
                    models.CheckConstraint(condition=models.Q(("month__gte", 1), ("month__lte", 12)), name="schedule_month_between_1_and_12"),
                    models.CheckConstraint(condition=models.Q(("year__gte", 2000)), name="schedule_year_from_2000"),
                    models.CheckConstraint(condition=(models.Q(("published_at__isnull", True), ("status", "draft")) | models.Q(("published_at__isnull", False), ("status", "published"))), name="schedule_publication_timestamp_matches_status"),
                ],
            },
        ),
        migrations.CreateModel(
            name="ScheduleDay",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("date", models.DateField()),
                ("is_day_off", models.BooleanField(default=False)),
                ("schedule_month", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="days", to="schedule.schedulemonth")),
            ],
            options={
                "ordering": ("date",),
                "constraints": [
                    models.UniqueConstraint(fields=("schedule_month", "date"), name="unique_day_in_schedule_month"),
                ],
            },
        ),
        migrations.CreateModel(
            name="Event",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("title", models.CharField(max_length=200)),
                ("event_type", models.CharField(choices=[("regular", "Обычное"), ("outing", "Выездное")], default="regular", max_length=10)),
                ("starts_at", models.TimeField()),
                ("capacity", models.PositiveIntegerField(blank=True, null=True)),
                ("organizer", models.CharField(blank=True, max_length=200)),
                ("status", models.CharField(choices=[("planned", "Запланировано"), ("completed", "Проведено"), ("cancelled", "Отменено")], default="planned", max_length=10)),
                ("cancellation_reason", models.TextField(blank=True)),
                ("actual_participants_count", models.PositiveIntegerField(blank=True, null=True)),
                ("series_note", models.CharField(blank=True, max_length=200)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("schedule_day", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="events", to="schedule.scheduleday")),
                ("series", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="events", to="schedule.eventseries")),
            ],
            options={
                "ordering": ("starts_at", "pk"),
                "constraints": [
                    models.UniqueConstraint(condition=models.Q(("event_type", "outing")), fields=("schedule_day",), name="one_outing_per_schedule_day"),
                    models.CheckConstraint(condition=(models.Q(("capacity__isnull", True)) | models.Q(("capacity__gte", 1))), name="event_capacity_null_or_positive"),
                    models.CheckConstraint(condition=(models.Q(("actual_participants_count__isnull", False), ("status", "completed")) | (~models.Q(("status", "completed")) & models.Q(("actual_participants_count__isnull", True)))), name="event_completion_requires_actual_count"),
                ],
            },
        ),
        migrations.CreateModel(
            name="OutingDetails",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("meetup_time", models.TimeField()),
                ("meetup_place", models.CharField(max_length=300)),
                ("venue", models.CharField(max_length=300)),
                ("route", models.TextField()),
                ("event", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name="outing_details", to="schedule.event")),
            ],
        ),
        migrations.CreateModel(
            name="OpenVisitPeriod",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("starts_at", models.TimeField()),
                ("ends_at", models.TimeField()),
                ("schedule_day", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="open_visit_periods", to="schedule.scheduleday")),
            ],
            options={
                "ordering": ("starts_at",),
                "constraints": [
                    models.CheckConstraint(condition=models.Q(("ends_at__gt", models.F("starts_at"))), name="open_visit_period_end_after_start"),
                ],
            },
        ),
        migrations.CreateModel(
            name="ScheduleRevision",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("revision_number", models.PositiveIntegerField()),
                ("snapshot", models.JSONField()),
                ("author_label", models.CharField(max_length=150)),
                ("reason", models.TextField(blank=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("author", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="schedule_revisions", to=settings.AUTH_USER_MODEL)),
                ("schedule_month", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="revisions", to="schedule.schedulemonth")),
            ],
            options={
                "ordering": ("-revision_number",),
                "constraints": [
                    models.UniqueConstraint(fields=("schedule_month", "revision_number"), name="unique_schedule_revision_number"),
                ],
            },
        ),
    ]
