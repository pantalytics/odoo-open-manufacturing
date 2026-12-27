# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from datetime import datetime, timedelta
from random import Random

from dateutil.relativedelta import relativedelta
from freezegun import freeze_time
from pytz import timezone, utc

from odoo import Command
from odoo.tests import tagged

from .test_maintenance import MONDAY, MaintenanceCase

# From, to. Hours after 24 are of the next day.
SHIFTS = {
    "day with a break": [(8, 12), (13, 17)],
    "two breaks": [(6, 9), (9.25, 12), (12.5, 14.5)],
    "two shifts": [(6, 14), (14, 22)],
    "night": [(22, 24), (24, 30)],
    "night with a break": [(20, 24), (24.5, 28)],
    "short": [(9, 11.5)],
}
ZONES = ("Europe/Amsterdam", "Australia/Sydney", "America/New_York", "UTC")


@tagged("post_install", "-at_install")
class TestCalendars(MaintenanceCase):
    """What holds for any working hours. A seed is a work center; the number of a failing one is in the message."""

    def _center(self, random):
        shifts = random.choice(list(SHIFTS.values()))
        days = sorted(random.sample(range(7), random.randint(3, 6)))
        lines = [
            ((day + start // 24) % 7, start % 24, stop - start // 24 * 24)
            for day in days
            for start, stop in shifts
        ]
        zone, other = random.sample(ZONES, 2)
        calendar = self.env["resource.calendar"].create(
            {
                "name": "Random",
                "tz": zone,
                "attendance_ids": [
                    Command.create(
                        {
                            "name": "Open",
                            "dayofweek": str(int(day)),
                            "hour_from": start,
                            "hour_to": stop,
                            "day_period": "morning",
                        }
                    )
                    for day, start, stop in lines
                ],
            }
        )
        center = self.env["mrp.workcenter"].create(
            {"name": "Random", "resource_calendar_id": calendar.id}
        )
        center.resource_id.tz = other
        zone = timezone(zone)

        def is_open(moment):
            """Counted here minute by minute, and not with what is tested."""
            local = utc.localize(moment).astimezone(zone)
            hour = local.hour + local.minute / 60
            return any(
                local.weekday() == day and start <= hour < stop
                for day, start, stop in lines
            )

        return center, is_open

    def _minutes(self, is_open, start, end):
        minutes = round((end - start).total_seconds() / 60)
        return sum(is_open(start + timedelta(minutes=n)) for n in range(minutes))

    def _open_moment(self, random, is_open, after):
        moment = after + timedelta(minutes=5 * random.randrange(7 * 24 * 12))
        while not is_open(moment):
            moment += timedelta(minutes=5)
        return moment

    def test_moves_keep_the_length(self):
        self.new.pan_confirmed = True
        for seed in range(25):
            random = Random(seed)
            center, is_open = self._center(random)
            now = MONDAY + timedelta(days=random.randrange(300))
            with self.subTest(seed=seed), freeze_time(now) as clock:
                start = self._open_moment(random, is_open, now)
                end = start + timedelta(minutes=5 * random.randint(2, 200))
                length = self._minutes(is_open, start, end)
                request = self._request(
                    pan_workcenter_id=center.id,
                    maintenance_type="preventive",
                    pan_block_workcenter=True,
                    schedule_date=start,
                    schedule_end=end,
                    recurring_maintenance=True,
                    repeat_unit=random.choice(("day", "week", "month")),
                )
                for move in random.choices(("taken", "cleared", "late", "next"), k=6):
                    if move == "cleared":
                        request.schedule_date = False
                    elif move == "late":
                        request.stage_id = self.new
                        request.archive_equipment_request()
                        clock.move_to(request.schedule_end + timedelta(hours=5))
                        request.reset_equipment_request()
                        request.recurring_maintenance = True
                    else:
                        if move == "taken":
                            self._taken(center, request)
                        request.stage_id = self.done
                        request = center.pan_maintenance_ids.sorted("id")[-1]
                    begin, stop = request.schedule_date, request.schedule_end
                    self.assertEqual(request.pan_leave_id.date_to, stop)
                    worked = self._minutes(is_open, begin, stop)
                    if not worked:  # the next one is on a day off
                        worked = (stop - begin).total_seconds() / 60
                    off = self._time_off(center, request, is_open)
                    self.assertAlmostEqual(worked - off, length, 0, (move, begin, stop))

    def _taken(self, center, request):
        """Something else at the time of the next one."""
        step = {f"{request.repeat_unit}s": 1}
        begin = request.schedule_date + relativedelta(**step)
        self.env["resource.calendar.leaves"].create(
            {
                "name": "Off",
                "resource_id": center.resource_id.id,
                "date_from": begin,
                "date_to": begin + timedelta(minutes=35),
            }
        )

    def _time_off(self, center, request, is_open):
        """Odoo plans on around time off that is in the middle of it."""
        begin, stop = request.schedule_date, request.schedule_end
        leaves = self.env["resource.calendar.leaves"].search(
            [
                ("resource_id", "=", center.resource_id.id),
                ("id", "!=", request.pan_leave_id.id),
                ("date_from", "<", stop),
                ("date_to", ">", begin),
            ]
        )
        return sum(
            self._minutes(
                is_open, max(begin, leave.date_from), min(stop, leave.date_to)
            )
            for leave in leaves
        )

    def test_downtime_is_start_to_finish(self):
        for seed in range(25):
            random = Random(seed)
            center, is_open = self._center(random)
            began = self._open_moment(
                random, is_open, MONDAY + timedelta(days=random.randrange(300))
            )
            noted = began + timedelta(minutes=random.randrange(0, 600))
            finished = noted + timedelta(minutes=random.randrange(1, 3000))
            how = random.choice(("hour", "plan", "now", "over"))
            values = {"schedule_date": began}
            if how == "plan":
                values["schedule_end"] = noted + timedelta(
                    minutes=random.randrange(1, 900)
                )
            elif how == "now":
                values, began = {}, noted
            elif how == "over":
                noted += timedelta(minutes=9)
                finished += timedelta(minutes=9)
                values["schedule_end"] = noted - timedelta(minutes=1)
            with self.subTest(seed=seed, how=how):
                with freeze_time(noted):
                    request = self._request(
                        pan_workcenter_id=center.id,
                        maintenance_type="corrective",
                        pan_block_workcenter=True,
                        stage_id=random.choice((self.new, self.busy)).id,
                        **values,
                    )
                    request.stage_id = self.busy
                with freeze_time(finished):
                    request.stage_id = self.done
                end = values["schedule_end"] if how == "over" else finished
                down = request.pan_downtime_ids
                self.assertEqual((down.date_start, down.date_end), (began, end))
                self.assertAlmostEqual(
                    down.duration, self._minutes(is_open, began, end), 1
                )

    def test_two_companies(self):
        """Each its own work center, hours and holiday, whoever is logged in where."""
        here, there = (
            self.env.company,
            self.env["res.company"].create({"name": "Abroad"}),
        )
        self.planner.company_ids |= there
        self.env.user.company_ids |= there
        hours = self.hours.copy({"company_id": there.id, "tz": "Europe/Amsterdam"})
        press = (
            self.env["mrp.workcenter"]
            .with_company(there)
            .create(
                {
                    "name": "Press",
                    "company_id": there.id,
                    "resource_calendar_id": hours.id,
                }
            )
        )
        teams = {
            company: self.env["maintenance.team"].create(
                {"name": company.name, "company_id": company.id}
            )
            for company in (here, there)
        }
        for company in (here, there):
            holiday = self.env["resource.calendar.leaves"].create(
                {
                    "name": f"Holiday {company.name}",
                    "calendar_id": False,
                    "date_from": MONDAY + timedelta(days=int(company == there)),
                    "date_to": MONDAY + timedelta(days=int(company == there), hours=23),
                }
            )
            holiday.company_id = company  # Odoo makes it the one of who looks first
        model = self.env["maintenance.request"].with_user(self.planner)
        for companies in (here | there, there | here):
            requests = model.with_context(allowed_company_ids=companies.ids).browse()
            with freeze_time("2034-12-31 20:00:00"):
                first, second = (
                    requests.create(
                        {
                            "name": "Oil",
                            "company_id": company.id,
                            "maintenance_team_id": teams[company].id,
                            "pan_workcenter_id": center.id,
                            "maintenance_type": "preventive",
                            "pan_block_workcenter": True,
                            "stage_id": self.busy.id,
                        }
                    ).sudo()
                    for company, center in ((here, self.saw), (there, press))
                )
                self.assertEqual(first.schedule_date, datetime(2035, 1, 2, 8))
                self.assertEqual(second.schedule_date, datetime(2035, 1, 1, 7))
                self.assertEqual(first.pan_leave_id.company_id, here)
                self.assertEqual(second.pan_leave_id.company_id, there)
            (first | second).unlink()
            with freeze_time("2035-01-03 09:00:00"):
                broken = requests.create(
                    {
                        "name": "Broken",
                        "company_id": there.id,
                        "maintenance_team_id": teams[there].id,
                        "pan_workcenter_id": press.id,
                        "pan_block_workcenter": True,
                        "stage_id": self.busy.id,
                    }
                )
            with freeze_time("2035-01-03 10:30:00"):
                broken.stage_id = self.done
            down = broken.sudo().pan_downtime_ids
            self.assertEqual((down.company_id, down.duration), (there, 90))
            only_here = self.env["mrp.workcenter.productivity"].with_user(self.planner)
            self.assertFalse(
                only_here.with_context(allowed_company_ids=here.ids).search(
                    [("id", "=", down.id)]
                )
            )
            broken.sudo().unlink()
