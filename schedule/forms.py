from django import forms

from .models import Event, EventSeries, OpenVisitPeriod, OutingDetails, ScheduleMonth


class MonthCreateForm(forms.Form):
    year = forms.IntegerField(min_value=2000, label="Год")
    month = forms.IntegerField(min_value=1, max_value=12, label="Месяц")

    def clean(self):
        cleaned_data = super().clean()
        year = cleaned_data.get("year")
        month = cleaned_data.get("month")
        if year and month and ScheduleMonth.objects.filter(year=year, month=month).exists():
            raise forms.ValidationError("Расписание на этот месяц уже существует.")
        return cleaned_data


class OpenVisitPeriodForm(forms.ModelForm):
    class Meta:
        model = OpenVisitPeriod
        fields = ("starts_at", "ends_at")
        labels = {
            "starts_at": "Начало",
            "ends_at": "Окончание",
        }
        widgets = {
            "starts_at": forms.TimeInput(attrs={"type": "time"}),
            "ends_at": forms.TimeInput(attrs={"type": "time"}),
        }


class EventForm(forms.ModelForm):
    class Meta:
        model = Event
        fields = (
            "title",
            "event_type",
            "starts_at",
            "capacity",
            "organizer",
            "series",
            "series_note",
        )
        labels = {
            "title": "Название",
            "event_type": "Тип мероприятия",
            "starts_at": "Время начала",
            "capacity": "Количество мест (пусто — без ограничения)",
            "organizer": "Организатор (необязательно)",
            "series": "Цикл (необязательно)",
            "series_note": "Пометка занятия (необязательно)",
        }
        widgets = {
            "starts_at": forms.TimeInput(attrs={"type": "time"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["series"].required = False
        self.fields["series"].queryset = EventSeries.objects.order_by("title")


class OutingDetailsForm(forms.ModelForm):
    class Meta:
        model = OutingDetails
        fields = ("meetup_time", "meetup_place", "venue", "route")
        labels = {
            "meetup_time": "Время встречи",
            "meetup_place": "Место встречи",
            "venue": "Место проведения",
            "route": "Маршрут",
        }
        widgets = {
            "meetup_time": forms.TimeInput(attrs={"type": "time"}),
            "route": forms.Textarea(attrs={"rows": 3}),
        }


class EventSeriesForm(forms.ModelForm):
    class Meta:
        model = EventSeries
        fields = ("title",)
        labels = {"title": "Название цикла"}


class EventStatusForm(forms.ModelForm):
    class Meta:
        model = Event
        fields = ("status", "actual_participants_count", "cancellation_reason")
        labels = {
            "status": "Состояние",
            "actual_participants_count": "Фактическое количество участников",
            "cancellation_reason": "Причина отмены (необязательно)",
        }

    def clean(self):
        cleaned_data = super().clean()
        status = cleaned_data.get("status")
        if status and status != Event.Status.COMPLETED:
            cleaned_data["actual_participants_count"] = None
        if status and status != Event.Status.CANCELLED:
            cleaned_data["cancellation_reason"] = ""
        return cleaned_data
