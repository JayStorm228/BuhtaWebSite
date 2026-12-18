import calendar
from datetime import date, time

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase

from .models import (
    Event,
    OpenVisitPeriod,
    OutingDetails,
    ScheduleDay,
    ScheduleMonth,
    ScheduleRevision,
)
from .services import (
    create_month_draft,
    edit_published_month,
    publish_month,
    validate_month_for_publication,
)


User = get_user_model()


class ScheduleDraftTests(TestCase):
    def test_create_month_draft_creates_every_calendar_day(self):
        month = create_month_draft(2027, 2)

        self.assertEqual(month.days.count(), calendar.monthrange(2027, 2)[1])
        self.assertEqual(month.days.first().date, date(2027, 2, 1))
        self.assertEqual(month.days.last().date, date(2027, 2, 28))

    def test_empty_day_blocks_publication(self):
        month = create_month_draft(2027, 2)
        first_day = month.days.get(date=date(2027, 2, 1))
        first_day.is_day_off = True
        first_day.save(update_fields=("is_day_off",))

        with self.assertRaises(ValidationError):
            validate_month_for_publication(month)

    def test_open_visit_period_requires_end_after_start(self):
        month = create_month_draft(2027, 2)
        day = month.days.get(date=date(2027, 2, 1))
        period = OpenVisitPeriod(
            schedule_day=day,
            starts_at=time(15, 0),
            ends_at=time(14, 0),
        )

        with self.assertRaises(ValidationError):
            period.full_clean()

    def test_day_off_cannot_have_an_event(self):
        month = create_month_draft(2027, 2)
        day = month.days.get(date=date(2027, 2, 1))
        day.is_day_off = True
        day.save(update_fields=("is_day_off",))
        event = Event.objects.create(
            schedule_day=day,
            title="Тестовое событие",
            starts_at=time(12, 0),
        )

        with self.assertRaises(ValidationError):
            event.full_clean()

    def test_outing_must_have_details_before_publication(self):
        month = create_month_draft(2027, 2)
        day = month.days.get(date=date(2027, 2, 1))
        day.is_day_off = True
        day.save(update_fields=("is_day_off",))
        for other_day in month.days.exclude(pk=day.pk):
            other_day.is_day_off = True
            other_day.save(update_fields=("is_day_off",))
        Event.objects.create(
            schedule_day=day,
            title="Выезд",
            event_type=Event.Type.OUTING,
            starts_at=time(12, 0),
        )

        with self.assertRaises(ValidationError):
            validate_month_for_publication(month)

    def test_published_month_creates_first_immutable_snapshot(self):
        month = create_month_draft(2027, 2)
        for day in month.days.all():
            day.is_day_off = True
            day.save(update_fields=("is_day_off",))

        user = User.objects.create_user(username="coordinator", password="test-pass-123")
        revision = publish_month(month.pk, user)

        month.refresh_from_db()
        self.assertEqual(month.status, ScheduleMonth.Status.PUBLISHED)
        self.assertEqual(revision.revision_number, 1)
        self.assertEqual(len(revision.snapshot["days"]), 28)
        self.assertEqual(revision.author_label, "coordinator")

    def test_published_edit_creates_new_snapshot_only_when_changed(self):
        month = create_month_draft(2027, 2)
        for day in month.days.all():
            day.is_day_off = True
            day.save(update_fields=("is_day_off",))
        user = User.objects.create_user(username="coordinator", password="test-pass-123")
        publish_month(month.pk, user)

        first_day = month.days.get(date=date(2027, 2, 1))
        with edit_published_month(month.pk, user, "Добавили СП"):
            first_day.is_day_off = False
            first_day.save(update_fields=("is_day_off",))
            OpenVisitPeriod.objects.create(
                schedule_day=first_day,
                starts_at=time(15, 0),
                ends_at=time(18, 0),
            )

        self.assertEqual(month.revisions.count(), 2)
        second_revision = month.revisions.get(revision_number=2)
        self.assertEqual(second_revision.reason, "Добавили СП")
        self.assertTrue(month.revisions.get(revision_number=1).snapshot["days"][0]["is_day_off"])
        self.assertEqual(
            second_revision.snapshot["days"][0]["open_visit_periods"][0]["starts_at"],
            "15:00:00",
        )

    def test_published_edit_that_breaks_calendar_rolls_back(self):
        month = create_month_draft(2027, 2)
        for day in month.days.all():
            day.is_day_off = True
            day.save(update_fields=("is_day_off",))
        user = User.objects.create_user(username="coordinator", password="test-pass-123")
        publish_month(month.pk, user)

        first_day = month.days.get(date=date(2027, 2, 1))
        with self.assertRaises(ValidationError):
            with edit_published_month(month.pk, user):
                first_day.is_day_off = False
                first_day.save(update_fields=("is_day_off",))

        first_day.refresh_from_db()
        self.assertTrue(first_day.is_day_off)
        self.assertEqual(month.revisions.count(), 1)

    def test_multiple_events_with_same_start_time_are_valid(self):
        month = create_month_draft(2027, 2)
        day = month.days.first()
        Event.objects.create(
            schedule_day=day,
            title="Первое мероприятие",
            starts_at=time(12, 0),
        )
        Event.objects.create(
            schedule_day=day,
            title="Второе мероприятие",
            starts_at=time(12, 0),
        )

        self.assertEqual(day.events.count(), 2)

    def test_schedule_revisions_are_immutable(self):
        month = create_month_draft(2027, 2)
        for day in month.days.all():
            day.is_day_off = True
            day.save(update_fields=("is_day_off",))
        user = User.objects.create_user(username="coordinator", password="test-pass-123")
        revision = publish_month(month.pk, user)

        revision.reason = "Переписанная причина"
        with self.assertRaises(ValidationError):
            revision.save()
        with self.assertRaises(ValidationError):
            revision.delete()

    def test_outing_details_are_required_and_validated(self):
        month = create_month_draft(2027, 2)
        for day in month.days.all():
            day.is_day_off = True
            day.save(update_fields=("is_day_off",))
        day = month.days.get(date=date(2027, 2, 1))
        day.is_day_off = False
        day.save(update_fields=("is_day_off",))
        event = Event.objects.create(
            schedule_day=day,
            title="Выезд",
            event_type=Event.Type.OUTING,
            starts_at=time(12, 0),
        )
        OutingDetails.objects.create(
            event=event,
            meetup_time=time(9, 0),
            meetup_place="",
            venue="Место проведения",
            route="Маршрут",
        )

        with self.assertRaises(ValidationError):
            validate_month_for_publication(month)

        outing = event.outing_details
        outing.meetup_place = "Место встречи"
        outing.save(update_fields=("meetup_place",))
        validate_month_for_publication(month)

    def test_completed_event_requires_actual_participant_count(self):
        month = create_month_draft(2027, 2)
        day = month.days.first()
        event = Event(
            schedule_day=day,
            title="Событие",
            starts_at=time(12, 0),
            status=Event.Status.COMPLETED,
        )

        with self.assertRaises(ValidationError):
            event.full_clean()

        event.actual_participants_count = 0
        event.full_clean()

    def test_only_one_outing_per_day(self):
        month = create_month_draft(2027, 2)
        day = month.days.first()
        Event.objects.create(
            schedule_day=day,
            title="Выезд 1",
            event_type=Event.Type.OUTING,
            starts_at=time(9, 0),
        )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Event.objects.create(
                    schedule_day=day,
                    title="Выезд 2",
                    event_type=Event.Type.OUTING,
                    starts_at=time(10, 0),
                )


class PublicScheduleViewsTests(TestCase):
    def setUp(self):
        self.month = create_month_draft(2027, 2)
        for day in self.month.days.all():
            day.is_day_off = True
            day.save(update_fields=("is_day_off",))

        self.first_day = self.month.days.get(date=date(2027, 2, 1))
        self.first_day.is_day_off = False
        self.first_day.save(update_fields=("is_day_off",))
        self.event = Event.objects.create(
            schedule_day=self.first_day,
            title="Открытое мероприятие",
            starts_at=time(12, 0),
        )

    def test_draft_month_is_not_publicly_listed(self):
        response = self.client.get("/schedule/")

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "2027-02")

    def test_published_month_is_listed_and_visible(self):
        user = User.objects.create_user(username="coordinator", password="test-pass-123")
        publish_month(self.month.pk, user)

        index_response = self.client.get("/schedule/")
        month_response = self.client.get("/schedule/2027/2/")

        self.assertContains(index_response, "2027-02")
        self.assertEqual(month_response.status_code, 200)
        self.assertContains(month_response, "Открытое мероприятие")
        self.assertContains(month_response, "Все мероприятия бесплатны")

    def test_event_page_is_not_public_before_month_publication(self):
        response = self.client.get(f"/schedule/events/{self.event.pk}/")

        self.assertEqual(response.status_code, 404)

    def test_event_page_is_public_after_month_publication(self):
        user = User.objects.create_user(username="coordinator", password="test-pass-123")
        publish_month(self.month.pk, user)

        response = self.client.get(f"/schedule/events/{self.event.pk}/")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Открытое мероприятие")


class CoordinatorInterfaceTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="coordinator",
            password="test-pass-123",
        )
        self.user.groups.add(Group.objects.get(name="coordinators"))
        self.client.force_login(self.user)

    def test_coordinator_can_open_month_list(self):
        response = self.client.get("/coordinator/schedule/")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Управление расписанием")

    def test_coordinator_can_create_month_draft(self):
        response = self.client.post(
            "/coordinator/schedule/",
            {"year": "2027", "month": "2"},
        )

        month = ScheduleMonth.objects.get(year=2027, month=2)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(month.status, ScheduleMonth.Status.DRAFT)
        self.assertEqual(month.days.count(), 28)

    def test_ordinary_user_cannot_open_coordinator_interface(self):
        ordinary_user = User.objects.create_user(
            username="visitor",
            password="test-pass-123",
        )
        self.client.force_login(ordinary_user)

        response = self.client.get("/coordinator/schedule/")

        self.assertEqual(response.status_code, 403)

    def test_adding_open_visit_period_opens_day_and_saves_period(self):
        month = create_month_draft(2027, 2)
        day = month.days.first()
        day.is_day_off = True
        day.save(update_fields=("is_day_off",))

        response = self.client.post(
            f"/coordinator/schedule/{month.pk}/",
            {
                "action": "add_period",
                "day_id": str(day.pk),
                "starts_at": "15:00",
                "ends_at": "18:00",
            },
        )

        day.refresh_from_db()
        self.assertEqual(response.status_code, 302)
        self.assertFalse(day.is_day_off)
        self.assertEqual(day.open_visit_periods.count(), 1)

    def test_adding_outing_requires_and_saves_outing_details(self):
        month = create_month_draft(2027, 2)
        day = month.days.first()

        response = self.client.post(
            f"/coordinator/schedule/{month.pk}/",
            {
                "action": "add_event",
                "day_id": str(day.pk),
                "title": "Выезд",
                "event_type": "outing",
                "starts_at": "12:00",
                "capacity": "10",
                "organizer": "",
                "series": "",
                "series_note": "",
                "meetup_time": "09:00",
                "meetup_place": "Остановка",
                "venue": "Музей",
                "route": "Маршрут группы",
            },
        )

        event = Event.objects.get(title="Выезд")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(event.event_type, Event.Type.OUTING)
        self.assertEqual(event.outing_details.meetup_place, "Остановка")
        self.assertEqual(event.capacity, 10)

    def test_published_month_edit_creates_new_revision(self):
        month = create_month_draft(2027, 2)
        for day in month.days.all():
            day.is_day_off = True
            day.save(update_fields=("is_day_off",))
        publish_month(month.pk, self.user)

        day = month.days.first()
        response = self.client.post(
            f"/coordinator/schedule/{month.pk}/",
            {
                "action": "add_period",
                "day_id": str(day.pk),
                "starts_at": "15:00",
                "ends_at": "18:00",
            },
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(month.revisions.count(), 2)
        self.assertFalse(day.__class__.objects.get(pk=day.pk).is_day_off)


class RoleAwareLoginTests(TestCase):
    def setUp(self):
        self.coordinator = User.objects.create_user(
            username="coordinator-login",
            password="test-pass-123",
        )
        self.coordinator.groups.add(Group.objects.get(name="coordinators"))
        self.visitor = User.objects.create_user(
            username="visitor-login",
            password="test-pass-123",
        )

    def test_coordinator_login_redirects_to_coordinator_workspace(self):
        response = self.client.post(
            "/accounts/login/",
            {"username": "coordinator-login", "password": "test-pass-123"},
        )

        self.assertRedirects(response, "/coordinator/schedule/")

    def test_ordinary_user_login_redirects_to_public_schedule(self):
        response = self.client.post(
            "/accounts/login/",
            {"username": "visitor-login", "password": "test-pass-123"},
        )

        self.assertRedirects(response, "/schedule/")


class CoordinatorEventStatusTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="event-coordinator",
            password="test-pass-123",
        )
        self.user.groups.add(Group.objects.get(name="coordinators"))
        self.client.force_login(self.user)
        self.month = create_month_draft(2027, 3)
        self.day = self.month.days.first()
        self.event = Event.objects.create(
            schedule_day=self.day,
            title="Проверка статуса",
            starts_at=time(13, 0),
        )

    def test_completed_event_requires_actual_count_and_accepts_zero(self):
        url = f"/coordinator/schedule/{self.month.pk}/"
        invalid_response = self.client.post(
            url,
            {
                "action": "update_event_status",
                "event_id": str(self.event.pk),
                "status": "completed",
                "actual_participants_count": "",
                "cancellation_reason": "",
            },
        )

        self.event.refresh_from_db()
        self.assertEqual(invalid_response.status_code, 302)
        self.assertEqual(self.event.status, Event.Status.PLANNED)
        self.assertIsNone(self.event.actual_participants_count)

        self.client.post(
            url,
            {
                "action": "update_event_status",
                "event_id": str(self.event.pk),
                "status": "completed",
                "actual_participants_count": "0",
                "cancellation_reason": "",
            },
        )

        self.event.refresh_from_db()
        self.assertEqual(self.event.status, Event.Status.COMPLETED)
        self.assertEqual(self.event.actual_participants_count, 0)

    def test_cancelled_event_can_have_no_reason(self):
        self.client.post(
            f"/coordinator/schedule/{self.month.pk}/",
            {
                "action": "update_event_status",
                "event_id": str(self.event.pk),
                "status": "cancelled",
                "actual_participants_count": "",
                "cancellation_reason": "",
            },
        )

        self.event.refresh_from_db()
        self.assertEqual(self.event.status, Event.Status.CANCELLED)
        self.assertEqual(self.event.cancellation_reason, "")

    def test_published_event_status_change_is_saved_in_history(self):
        for day in self.month.days.exclude(pk=self.day.pk):
            day.is_day_off = True
            day.save(update_fields=("is_day_off",))
        publish_month(self.month.pk, self.user)

        self.client.post(
            f"/coordinator/schedule/{self.month.pk}/",
            {
                "action": "update_event_status",
                "event_id": str(self.event.pk),
                "status": "completed",
                "actual_participants_count": "4",
                "cancellation_reason": "",
            },
        )

        self.event.refresh_from_db()
        self.assertEqual(self.event.status, Event.Status.COMPLETED)
        self.assertEqual(self.month.revisions.count(), 2)
        latest = self.month.revisions.get(revision_number=2)
        self.assertEqual(
            latest.snapshot["days"][0]["events"][0]["actual_participants_count"],
            4,
        )


class CoordinatorEventEditingTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="editing-coordinator",
            password="test-pass-123",
        )
        self.user.groups.add(Group.objects.get(name="coordinators"))
        self.client.force_login(self.user)
        self.month = create_month_draft(2027, 4)
        self.day = self.month.days.first()
        self.event = Event.objects.create(
            schedule_day=self.day,
            title="Старое название",
            starts_at=time(12, 0),
        )
        for day in self.month.days.exclude(pk=self.day.pk):
            day.is_day_off = True
            day.save(update_fields=("is_day_off",))
        publish_month(self.month.pk, self.user)

    def test_editing_published_event_creates_revision(self):
        response = self.client.post(
            f"/coordinator/events/{self.event.pk}/edit/",
            {
                "title": "Новое название",
                "event_type": "regular",
                "starts_at": "14:00",
                "capacity": "",
                "organizer": "",
                "series": "",
                "series_note": "",
                "meetup_time": "",
                "meetup_place": "",
                "venue": "",
                "route": "",
            },
        )

        self.event.refresh_from_db()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.event.title, "Новое название")
        self.assertEqual(self.month.revisions.count(), 2)
        latest = self.month.revisions.get(revision_number=2)
        self.assertEqual(latest.snapshot["days"][0]["events"][0]["title"], "Новое название")

    def test_deleting_last_event_can_turn_day_into_day_off(self):
        response = self.client.post(
            f"/coordinator/events/{self.event.pk}/delete/",
            {"make_day_off": "1"},
        )

        self.day.refresh_from_db()
        self.assertEqual(response.status_code, 302)
        self.assertFalse(Event.objects.filter(pk=self.event.pk).exists())
        self.assertTrue(self.day.is_day_off)
        self.assertEqual(self.month.revisions.count(), 2)

    def test_deleting_last_event_without_day_off_is_rolled_back(self):
        response = self.client.post(
            f"/coordinator/events/{self.event.pk}/delete/",
            {},
        )

        self.day.refresh_from_db()
        self.assertEqual(response.status_code, 302)
        self.assertTrue(Event.objects.filter(pk=self.event.pk).exists())
        self.assertFalse(self.day.is_day_off)
        self.assertEqual(self.month.revisions.count(), 1)


class CoordinatorScheduleHistoryTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="history-coordinator",
            password="test-pass-123",
        )
        self.user.groups.add(Group.objects.get(name="coordinators"))
        self.client.force_login(self.user)
        self.month = create_month_draft(2027, 5)
        for day in self.month.days.all():
            day.is_day_off = True
            day.save(update_fields=("is_day_off",))
        publish_month(self.month.pk, self.user)

        day = self.month.days.first()
        with edit_published_month(self.month.pk, self.user, "Добавили свободное посещение"):
            day.is_day_off = False
            day.save(update_fields=("is_day_off",))
            OpenVisitPeriod.objects.create(
                schedule_day=day,
                starts_at=time(15, 0),
                ends_at=time(18, 0),
            )

    def test_coordinator_can_view_revision_history(self):
        response = self.client.get(
            f"/coordinator/schedule/{self.month.pk}/history/"
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Версия 2")
        self.assertContains(response, "history-coordinator")
        self.assertContains(response, "Добавили свободное посещение")
