from contextlib import contextmanager

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods

from .forms import (
    EventForm,
    EventSeriesForm,
    EventStatusForm,
    MonthCreateForm,
    OpenVisitPeriodForm,
    OutingDetailsForm,
)
from .models import (
    Event,
    EventSeries,
    OpenVisitPeriod,
    OutingDetails,
    ScheduleDay,
    ScheduleMonth,
)
from .permissions import coordinator_required
from .services import create_month_draft, edit_published_month, publish_month


@contextmanager
def _month_edit(schedule_month, user, reason):
    if schedule_month.status == ScheduleMonth.Status.PUBLISHED:
        with edit_published_month(schedule_month.pk, user, reason) as locked_month:
            yield locked_month
    else:
        with transaction.atomic():
            yield schedule_month


@coordinator_required
@require_http_methods(["GET", "POST"])
def month_list(request):
    if request.method == "POST":
        form = MonthCreateForm(request.POST)
        if form.is_valid():
            try:
                month = create_month_draft(
                    form.cleaned_data["year"],
                    form.cleaned_data["month"],
                )
            except IntegrityError:
                form.add_error(None, "Расписание на этот месяц уже существует.")
            except (ValueError, ValidationError) as error:
                form.add_error(None, str(error))
            else:
                messages.success(request, f"Черновик {month} создан.")
                return redirect("coordinator:month_detail", month_id=month.pk)
    else:
        form = MonthCreateForm()

    months = ScheduleMonth.objects.order_by("-year", "-month")
    return render(
        request,
        "schedule/coordinator/month_list.html",
        {"form": form, "months": months},
    )


@coordinator_required
@require_http_methods(["GET", "POST"])
def month_detail(request, month_id):
    schedule_month = get_object_or_404(ScheduleMonth, pk=month_id)

    if request.method == "POST":
        action = request.POST.get("action")
        day = None
        day_id = request.POST.get("day_id")
        if day_id:
            day = get_object_or_404(
                ScheduleDay,
                pk=day_id,
                schedule_month=schedule_month,
            )

        try:
            if action == "day_off" and day:
                with _month_edit(schedule_month, request.user, "Изменение дня расписания"):
                    if day.events.exists() or day.open_visit_periods.exists():
                        raise ValidationError(
                            "Сначала удалите мероприятия и интервалы СП этого дня."
                        )
                    day.is_day_off = True
                    day.save(update_fields=("is_day_off",))
                messages.success(request, "День отмечен как выходной.")

            elif action == "add_period" and day:
                form = OpenVisitPeriodForm(request.POST)
                if form.is_valid():
                    with _month_edit(schedule_month, request.user, "Добавлен интервал СП"):
                        day.is_day_off = False
                        day.save(update_fields=("is_day_off",))
                        period = form.save(commit=False)
                        period.schedule_day = day
                        period.save()
                    messages.success(request, "Интервал СП добавлен.")
                else:
                    messages.error(request, form.errors.as_text())

            elif action == "add_event" and day:
                event_form = EventForm(request.POST)
                outing_form = OutingDetailsForm(request.POST)
                if event_form.is_valid():
                    is_outing = (
                        event_form.cleaned_data["event_type"] == Event.Type.OUTING
                    )
                    if not is_outing or outing_form.is_valid():
                        with _month_edit(
                            schedule_month,
                            request.user,
                            "Добавлено мероприятие",
                        ):
                            day.is_day_off = False
                            day.save(update_fields=("is_day_off",))
                            event = event_form.save(commit=False)
                            event.schedule_day = day
                            event.save()
                            if is_outing:
                                outing = outing_form.save(commit=False)
                                outing.event = event
                                outing.save()
                        messages.success(request, "Мероприятие добавлено.")
                    else:
                        messages.error(request, outing_form.errors.as_text())
                else:
                    messages.error(request, event_form.errors.as_text())

            elif action == "update_event_status":
                event_id = request.POST.get("event_id")
                event = get_object_or_404(
                    Event,
                    pk=event_id,
                    schedule_day__schedule_month=schedule_month,
                )
                form = EventStatusForm(request.POST, instance=event)
                if form.is_valid():
                    with _month_edit(
                        schedule_month,
                        request.user,
                        "Изменено состояние мероприятия",
                    ):
                        updated_event = form.save(commit=False)
                        updated_event.full_clean()
                        updated_event.save()
                    messages.success(request, "Состояние мероприятия обновлено.")
                else:
                    messages.error(request, form.errors.as_text())

            elif action == "add_series":
                form = EventSeriesForm(request.POST)
                if form.is_valid():
                    form.save()
                    messages.success(request, "Цикл создан.")
                else:
                    messages.error(request, form.errors.as_text())

            elif action == "publish":
                publish_month(schedule_month.pk, request.user)
                messages.success(request, "Месячное расписание опубликовано.")

            else:
                messages.error(request, "Неизвестное действие.")

        except (ValidationError, IntegrityError) as error:
            messages.error(request, str(error))

        return redirect("coordinator:month_detail", month_id=schedule_month.pk)

    schedule_month = ScheduleMonth.objects.prefetch_related(
        "days__open_visit_periods",
        "days__events__series",
        "days__events__outing_details",
    ).get(pk=month_id)
    return render(
        request,
        "schedule/coordinator/month_detail.html",
        {
            "schedule_month": schedule_month,
            "period_form": OpenVisitPeriodForm(),
            "event_form": EventForm(),
            "event_status_form": EventStatusForm(),
            "outing_form": OutingDetailsForm(),
            "series_form": EventSeriesForm(),
            "series_list": EventSeries.objects.order_by("title"),
        },
    )


@coordinator_required
@require_http_methods(["GET", "POST"])
def event_edit(request, event_id):
    event = get_object_or_404(
        Event.objects.select_related("schedule_day__schedule_month"),
        pk=event_id,
    )
    schedule_month = event.schedule_day.schedule_month
    try:
        existing_outing = event.outing_details
    except OutingDetails.DoesNotExist:
        existing_outing = None

    if request.method == "POST":
        event_form = EventForm(request.POST, instance=event)
        if event_form.is_valid():
            is_outing = event_form.cleaned_data["event_type"] == Event.Type.OUTING
            outing_form = None
            if is_outing:
                outing_instance = existing_outing or OutingDetails(event=event)
                outing_form = OutingDetailsForm(request.POST, instance=outing_instance)

            if not is_outing or outing_form.is_valid():
                try:
                    with _month_edit(
                        schedule_month,
                        request.user,
                        "Изменено мероприятие",
                    ):
                        updated_event = event_form.save(commit=False)
                        updated_event.full_clean()
                        updated_event.save()
                        if is_outing:
                            outing = outing_form.save(commit=False)
                            outing.event = updated_event
                            outing.save()
                        elif existing_outing:
                            existing_outing.delete()
                except (ValidationError, IntegrityError) as error:
                    messages.error(request, str(error))
                else:
                    messages.success(request, "Мероприятие обновлено.")
                    return redirect(
                        "coordinator:month_detail",
                        month_id=schedule_month.pk,
                    )
            elif outing_form:
                messages.error(request, outing_form.errors.as_text())
        else:
            outing_form = OutingDetailsForm(
                request.POST,
                instance=existing_outing,
            )
    else:
        event_form = EventForm(instance=event)
        outing_form = OutingDetailsForm(instance=existing_outing)

    return render(
        request,
        "schedule/coordinator/event_edit.html",
        {
            "event": event,
            "event_form": event_form,
            "outing_form": outing_form,
        },
    )


@coordinator_required
@require_http_methods(["POST"])
def event_delete(request, event_id):
    event = get_object_or_404(
        Event.objects.select_related("schedule_day__schedule_month"),
        pk=event_id,
    )
    day = event.schedule_day
    schedule_month = day.schedule_month

    try:
        with _month_edit(
            schedule_month,
            request.user,
            "Удалено мероприятие",
        ):
            event.delete()
            has_activity = day.events.exists() or day.open_visit_periods.exists()
            make_day_off = request.POST.get("make_day_off") == "1"
            if make_day_off and has_activity:
                raise ValidationError(
                    "Нельзя отметить выходным день, в котором остались активности."
                )
            if make_day_off:
                day.is_day_off = True
                day.save(update_fields=("is_day_off",))
    except (ValidationError, IntegrityError) as error:
        messages.error(request, str(error))
    else:
        messages.success(request, "Мероприятие удалено.")

    return redirect("coordinator:month_detail", month_id=schedule_month.pk)


@coordinator_required
@require_http_methods(["POST"])
def period_delete(request, period_id):
    period = get_object_or_404(
        OpenVisitPeriod.objects.select_related("schedule_day__schedule_month"),
        pk=period_id,
    )
    day = period.schedule_day
    schedule_month = day.schedule_month

    try:
        with _month_edit(
            schedule_month,
            request.user,
            "Удалён интервал СП",
        ):
            period.delete()
            has_activity = day.events.exists() or day.open_visit_periods.exists()
            make_day_off = request.POST.get("make_day_off") == "1"
            if make_day_off and has_activity:
                raise ValidationError(
                    "Нельзя отметить выходным день, в котором остались активности."
                )
            if make_day_off:
                day.is_day_off = True
                day.save(update_fields=("is_day_off",))
    except (ValidationError, IntegrityError) as error:
        messages.error(request, str(error))
    else:
        messages.success(request, "Интервал СП удалён.")

    return redirect("coordinator:month_detail", month_id=schedule_month.pk)


@coordinator_required
@require_http_methods(["GET"])
def month_history(request, month_id):
    schedule_month = get_object_or_404(ScheduleMonth, pk=month_id)
    revisions = schedule_month.revisions.order_by("-revision_number")
    return render(
        request,
        "schedule/coordinator/month_history.html",
        {"schedule_month": schedule_month, "revisions": revisions},
    )
