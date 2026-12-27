from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import recurrence
from django import forms
from django.core.exceptions import ValidationError
from django.test import SimpleTestCase
from django.utils.formats import date_format
from recurrence.forms import RecurrenceWidget

from ephios_resourcekits import repeats

OSLO = ZoneInfo("Europe/Oslo")


def at(*args):
    return datetime(*args, tzinfo=OSLO)


def rules(text):
    return recurrence.deserialize(text)


def fmt(year, month, day):
    return date_format(date(year, month, day), "SHORT_DATE_FORMAT")


class ScheduleTests(SimpleTestCase):
    def test_endless_rules_come_round_after_whole_calendar_cycles(self):
        for text, count in (
            ("RRULE:FREQ=WEEKLY", 1),
            ("RRULE:FREQ=WEEKLY;INTERVAL=3", 1),  # 400 years hold a whole number of 3 weeks
            ("RRULE:FREQ=WEEKLY;INTERVAL=5", 5),
            ("RRULE:FREQ=MONTHLY;INTERVAL=7", 7),
            ("RRULE:FREQ=YEARLY;INTERVAL=3", 3),
            ("RRULE:FREQ=DAILY;INTERVAL=2", 2),
            ("RRULE:FREQ=DAILY;INTERVAL=2;COUNT=4", 1),  # an ended rule never comes round
            ("RRULE:FREQ=WEEKLY;INTERVAL=2\nRRULE:FREQ=YEARLY;INTERVAL=3", 6),
        ):
            with self.subTest(text=text):
                self.assertEqual(repeats.cycles(rules(text)), count)

    def test_the_picker_dates_take_the_whole_day_and_the_start_time(self):
        # The picker sends dates as local midnight in UTC.
        fitted = repeats.fit(
            rules(
                "RRULE:FREQ=WEEKLY;UNTIL=20261107T230000Z\n"
                "RDATE:20261111T230000Z\nEXDATE:20261031T230000Z"
            ),
            at(2026, 10, 25, 10),
        )
        self.assertEqual(fitted.rrules[0].until, at(2026, 11, 8, 23, 59, 59))
        self.assertEqual(fitted.rdates, [at(2026, 11, 12, 10)])
        self.assertEqual(fitted.exdates, [at(2026, 11, 1, 10)])
        self.assertEqual(
            repeats.occurrences(fitted, at(2026, 10, 25, 10), at(2026, 10, 1), at(2027, 1, 1)),
            [at(2026, 10, 25, 10), at(2026, 11, 8, 10), at(2026, 11, 12, 10)],
        )

    def test_an_end_before_the_start_is_refused_and_lone_exclusions_are_dropped(self):
        with self.assertRaises(ValidationError):
            repeats.fit(rules("RRULE:FREQ=WEEKLY;UNTIL=20261023T220000Z"), at(2026, 10, 25, 10))
        self.assertFalse(repeats.fit(rules("EXDATE:20261031T230000Z"), at(2026, 10, 25, 10)))

    def test_a_weekly_series_keeps_its_clock_time_across_daylight_saving(self):
        starts = repeats.occurrences(
            rules("RRULE:FREQ=WEEKLY"), at(2026, 10, 18, 8), at(2026, 10, 1), at(2026, 11, 1)
        )
        self.assertEqual([start.hour for start in starts], [8, 8])
        self.assertEqual(
            starts[1].astimezone(UTC) - starts[0].astimezone(UTC), timedelta(days=7, hours=1)
        )

    def test_schedules_read_in_words(self):
        dec31 = fmt(2026, 12, 31)
        dec24 = fmt(2026, 12, 24)
        dec25 = fmt(2026, 12, 25)
        for text, words in (
            ("", ""),
            ("RRULE:FREQ=WEEKLY", "Every week"),
            ("RRULE:FREQ=MONTHLY;INTERVAL=3", "Every 3 months"),
            (
                "RRULE:FREQ=WEEKLY;UNTIL=20261231T225959Z;BYDAY=MO,TH",
                f"Every week on Monday and Thursday, until {dec31}",
            ),
            ("RRULE:FREQ=MONTHLY;BYDAY=+1MO", "Every month on the first Monday"),
            ("RRULE:FREQ=MONTHLY;BYDAY=FR;BYSETPOS=-1", "Every month on the last Friday"),
            (
                "RRULE:FREQ=MONTHLY;BYMONTHDAY=1,15,-1",
                "Every month on day 1 and 15 and the last day",
            ),
            (
                "RRULE:FREQ=MONTHLY;BYMONTHDAY=28,29,30;BYSETPOS=-1",
                "Every month on day 30, or the last day of shorter months",
            ),
            (
                "RRULE:FREQ=YEARLY;COUNT=3;BYMONTH=6;BYMONTHDAY=15",
                "Every year in June on day 15, 3 times",
            ),
            (
                (
                    "RRULE:FREQ=DAILY;INTERVAL=2\nEXRULE:FREQ=WEEKLY;BYDAY=SA,SU\n"
                    "RDATE:20261224T090000Z\nEXDATE:20261225T090000Z"
                ),
                (
                    f"Every 2 days; except every week on Saturday and Sunday; also {dec24}; "
                    f"except {dec25}"
                ),
            ),
        ):
            with self.subTest(text=text):
                self.assertEqual(repeats.describe(rules(text)), words)

    def test_helpers_and_field_validation(self):
        weekly = rules("RRULE:FREQ=WEEKLY;COUNT=3")
        first = at(2026, 11, 2, 18)
        self.assertEqual(repeats.next_after(weekly, first, first), at(2026, 11, 9, 18))
        self.assertEqual(repeats.last_start(weekly, first), at(2026, 11, 16, 18))
        self.assertIsNone(repeats.last_start(rules("RRULE:FREQ=WEEKLY"), first))
        self.assertEqual(repeats.settles(weekly, first), at(2026, 11, 16, 18))
        self.assertEqual(repeats.cycle_length(2), timedelta(days=repeats.CYCLE_DAYS * 2))
        self.assertEqual(repeats.describe_text("RRULE:FREQ=WEEKLY"), "Every week")
        self.assertEqual(repeats.describe_text("not a rule"), "")

        with self.assertRaises(ValidationError):
            repeats.occurrences(
                rules("RRULE:FREQ=DAILY"), first, first, first + timedelta(days=20), limit=5
            )

        field = repeats.RepeatsField()
        self.assertEqual(str(field.clean("RRULE:FREQ=WEEKLY")), "RRULE:FREQ=WEEKLY")
        self.assertFalse(field.has_changed(rules("RRULE:FREQ=WEEKLY"), "RRULE:FREQ=WEEKLY"))
        self.assertTrue(field.has_changed(rules("RRULE:FREQ=WEEKLY"), "RRULE:FREQ=MONTHLY"))
        with self.assertRaises(ValidationError):
            field.clean("RRULE:INVALID")

    def test_repeats_field_uses_stock_django_recurrence_widget_with_any_field_name(self):
        class MaintenanceScheduleForm(forms.Form):
            maintenance_repeats = repeats.RepeatsField()

        form = MaintenanceScheduleForm(
            initial={"maintenance_repeats": rules("RRULE:FREQ=MONTHLY")}
        )
        field = form.fields["maintenance_repeats"]
        self.assertIsInstance(field.widget, RecurrenceWidget)
        self.assertEqual(type(field.widget), RecurrenceWidget)
        rendered = str(form["maintenance_repeats"])
        self.assertIn('name="maintenance_repeats"', rendered)
        self.assertNotIn('name="recurrence"', rendered)
        self.assertIn("recurrence-widget", rendered)
        self.assertIn("RRULE:FREQ=MONTHLY", rendered)
        self.assertIn("recurrence-widget.js", str(form.media))
