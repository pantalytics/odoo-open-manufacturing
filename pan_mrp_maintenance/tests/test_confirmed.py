# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import importlib.util
from datetime import datetime, timedelta

from freezegun import freeze_time

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import tagged
from odoo.tools.misc import file_path

from .test_maintenance import MONDAY, MaintenanceCase


@tagged("post_install", "-at_install")
class TestConfirmed(MaintenanceCase):
    """From which stage a request blocks its work center, and when."""

    def _hours(self, request):
        """When it is planned, in hours from that Monday; the time off is the same."""
        leave = request.pan_leave_id
        self.assertEqual(
            (leave.date_from, leave.date_to),
            (request.schedule_date, request.schedule_end),
        )
        self.assertEqual(leave.resource_id, request.pan_workcenter_id.resource_id)
        return tuple(
            (moment - MONDAY).total_seconds() / 3600
            for moment in (leave.date_from, leave.date_to)
        )

    def test_only_from_a_confirmed_stage(self):
        with freeze_time("2034-12-28 08:00:00"):
            request = self._blocked(8, 10, stage_id=self.new.id)
            self.assertFalse(request.pan_leave_id)
            self.assertEqual(self._planned()[0], 8)
            request.stage_id = self.busy
            self.assertEqual(self._planned()[0], 10)
            request.stage_id = self.new
            self.assertEqual(self._planned()[0], 8)

    def test_stage_is_changed(self):
        with freeze_time("2034-12-28 08:00:00"):
            request = self._blocked(8, 10, stage_id=self.new.id)
            cancelled = self._blocked(8, 10, stage_id=self.new.id, archive=True)
            self.new.pan_confirmed = True
            self.assertEqual(self._hours(request), (8, 10))
            self.assertFalse(cancelled.pan_leave_id)
            self.new.pan_confirmed = False
            self.assertFalse(request.pan_leave_id)
            self.new.write({"pan_confirmed": True, "done": True})
            self.assertFalse(request.pan_leave_id)

    def test_new_installation(self):
        stages = self.env["maintenance.stage"].search([])
        stages.pan_confirmed = False
        stages._pan_confirm_open()
        self.assertFalse(self.new.pan_confirmed)
        self.assertTrue(self.busy.pan_confirmed)
        self.assertFalse(self.done.pan_confirmed)

    def _update(self, to, version):
        path = file_path(f"pan_mrp_maintenance/migrations/{to}/post-migrate.py")
        spec = importlib.util.spec_from_file_location("post_migrate", path)
        script = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(script)
        self.env.flush_all()
        script.migrate(self.env.cr, version)
        self.env.invalidate_all()

    def test_update(self):
        """What blocked before the update blocks after it: every stage that is not done was confirmed."""
        stages = self.env["maintenance.stage"].search([])
        stages.pan_confirmed = False
        self._update("19.0.1.1.0", "19.0.1.0.0")
        for stage in stages:
            self.assertEqual(stage.pan_confirmed, not stage.done, stage.name)

    def test_work_orders_first(self):
        with freeze_time("2034-12-28 08:00:00"):
            self._plan(2)  # 8 to 10
            request = self._blocked(9, 11)
            self.assertEqual(self._hours(request), (10, 12))
            self.assertIn("first free moment", request.message_ids[0].body)
            request.schedule_date = MONDAY + timedelta(hours=8, minutes=30)
            self.assertEqual(self._hours(request)[0], 10)

    def test_time_off_first(self):
        """Time off of the work center, of everybody, and another request that blocks it."""
        # Time Off takes a closing day for the clock of who types it.
        self.env.user.tz = self.hours.tz
        with freeze_time("2034-12-28 08:00:00"):
            for start, resource in ((8, self.saw.resource_id.id), (9, False)):
                self.env["resource.calendar.leaves"].create(
                    {
                        "name": "Off",
                        "resource_id": resource,
                        "calendar_id": self.hours.id,
                        "date_from": MONDAY + timedelta(hours=start),
                        "date_to": MONDAY + timedelta(hours=start + 1),
                    }
                )
            first = self._blocked(8, 9)
            self.assertEqual(self._hours(first), (10, 11))
            self.assertEqual(self._hours(self._blocked(10, 11)), (11, 12))
            self.assertEqual(self._hours(first), (10, 11))
            elsewhere = self._request(
                pan_workcenter_id=self.saw_2.id,
                pan_block_workcenter=True,
                schedule_date=MONDAY + timedelta(hours=8),
            )
            self.assertEqual(self._hours(elsewhere), (8, 9))

    def test_outside_working_hours(self):
        """Maintenance in the weekend is on purpose: closed is free."""
        with freeze_time("2034-12-28 08:00:00"):
            self.assertEqual(self._hours(self._blocked(-40, -38)), (-40, -38))

    def test_nothing_else_moves_it(self):
        """Planned once, it stays where it is: another name, another confirmed stage, the next work order."""
        with freeze_time("2034-12-28 08:00:00"):
            request = self._blocked(9, 11)
            workorder = self._plan(2)
            workorder.write(
                {
                    "date_start": MONDAY + timedelta(hours=8),
                    "date_finished": MONDAY + timedelta(hours=10),
                }
            )
            request.name = "Blade and belt"
            self.assertEqual(self._hours(request), (9, 11))
            self.assertEqual(request.pan_leave_id.name, "Blade and belt")
            self.assertEqual(request.pan_planned_count, 1)

    def test_without_a_time(self):
        with freeze_time("2034-12-28 08:00:00"):
            self._blocked(8, 9)
        with freeze_time("2035-01-01 08:20:40"):
            request = self._request(
                pan_block_workcenter=True,
                stage_id=self.new.id,
                maintenance_type="preventive",
            )
            self.assertFalse(request.schedule_date)
            request.stage_id = self.busy
            self.assertEqual(self._hours(request), (9, 10))
            request.schedule_date = False
            self.assertEqual(self._hours(request), (9, 10))
        with freeze_time("2035-01-01 20:00:00"):
            closed = self._request(
                pan_block_workcenter=True, maintenance_type="preventive"
            )
            self.assertEqual(self._hours(closed), (32, 33), "Tuesday 8 o'clock")

    def test_a_time_that_is_over(self):
        """Confirmed after the planned time: from now on. Given as over: that is when it was."""
        with freeze_time("2035-01-01 10:00:00"):
            late = self._blocked(8, 9, stage_id=self.new.id)
            late.stage_id = self.busy
            self.assertEqual(self._hours(late), (10, 11))
            self.assertIn("The planned time was over", late.message_ids[0].body)
            self.assertNotIn("not free", "".join(late.message_ids.mapped("body")))
            self.assertEqual(self._hours(self._blocked(8, 9)), (8, 9))
            busy = self._blocked(9.5, 10.5, stage_id=self.new.id)
            busy.stage_id = self.busy
            self.assertEqual(self._hours(busy), (9.5, 10.5))

    def test_reopened_too_late(self):
        """Preventive maintenance that was cancelled and comes back after its time is planned from now, as long as it was."""
        with freeze_time("2035-01-01 10:25:00"):
            request = self._blocked(11, 11.75)
            request.archive_equipment_request()
        with freeze_time("2035-01-01 14:35:00"):
            request.reset_equipment_request()
            self.assertFalse(request.pan_leave_id)
            request.stage_id = self.busy
            leave = request.pan_leave_id
            self.assertEqual(leave.date_from, MONDAY + timedelta(hours=14, minutes=35))
            self.assertEqual(leave.date_to - leave.date_from, timedelta(minutes=45))

    def test_moved_twice(self):
        """Two hours over the night stay two hours."""
        with freeze_time("2035-01-01 14:25:00"):
            request = self._blocked(15, 17)
            self._blocked(15, 16, pan_workcenter_id=self.saw_2.id)
            request.write(
                {
                    "schedule_date": MONDAY + timedelta(hours=16),
                    "schedule_end": MONDAY + timedelta(hours=33),
                }
            )
            self.assertEqual(self._hours(request), (16, 33))
            request.schedule_date = False
            self.assertEqual(
                request.schedule_end - request.schedule_date, timedelta(hours=2)
            )

    def test_no_working_hours(self):
        self.saw.resource_calendar_id = False
        with freeze_time("2034-12-28 08:00:00"):
            first = self._blocked(8, 10)
            self.assertEqual(self._hours(first), (8, 10))
            self.assertEqual(self._hours(self._blocked(9, 10)), (10, 11))

    def test_never_free(self):
        self.hours.attendance_ids.unlink()
        with freeze_time("2034-12-28 08:00:00"), self.assertRaises(UserError):
            self._request(pan_block_workcenter=True, maintenance_type="preventive")

    # -- the rules of the time, one row of the table each ----------------------------------------

    def test_breakdown_without_a_time(self):
        """It is down now, whatever is planned there: that work has to move."""
        with freeze_time("2035-01-01 07:30:00"):
            self._plan(4)
        with freeze_time("2035-01-01 09:20:40"):
            request = self._request(pan_block_workcenter=True, stage_id=self.new.id)
            self.assertFalse(request.schedule_date)
            request.stage_id = self.busy
            begun = MONDAY + timedelta(hours=9, minutes=20)
            self.assertEqual(request.schedule_date, begun)
            self.assertEqual(request.pan_leave_id.date_from, begun)
            self.assertEqual(request.pan_planned_count, 1)
        with freeze_time("2035-01-01 11:50:00"):
            request.stage_id = self.done
            self.assertEqual(request.pan_downtime_ids.duration, 150)

    def test_repeats_too_late(self):
        """Finished three weeks late, the next one is over as well: it blocks from now, and says so."""
        self.new.pan_confirmed = True
        with freeze_time("2035-01-01 07:00:00"):
            request = self._blocked(8, 10, recurring_maintenance=True)
        with freeze_time("2035-01-22 09:15:00"):
            request.stage_id = self.done
            following = self.saw.pan_maintenance_ids - request
            now = MONDAY + timedelta(days=21, hours=9, minutes=15)
            self.assertEqual(following.pan_leave_id.date_from, now)
            self.assertEqual(following.pan_leave_id.date_to, now + timedelta(hours=2))
            bodies = "".join(following.message_ids.mapped("body"))
            self.assertIn("The planned time was over", bodies)

    def test_stage_is_confirmed_too_late(self):
        with freeze_time("2035-01-01 10:25:00"):
            late = self._blocked(8, 9.5, stage_id=self.new.id)
            broken = self._blocked(
                8, 9.5, stage_id=self.new.id, maintenance_type="corrective"
            )
            self.new.pan_confirmed = True
            self.assertEqual(
                late.pan_leave_id.date_from, MONDAY + timedelta(hours=10, minutes=25)
            )
            self.assertEqual(self._hours(broken), (8, 9.5))

    def test_keeps_its_working_hours(self):
        """9 to 14 with a break is 4 hours, and stays that: moved, cleared, repeated."""
        self.new.pan_confirmed = True
        with freeze_time("2035-01-01 07:00:00"):
            self._blocked(8, 9)
            request = self._blocked(8, 13, recurring_maintenance=True)
            self.assertEqual(self._hours(request), (9, 14))
            for _turn in range(4):
                request.schedule_date = False
                self.assertEqual(self._hours(request), (9, 14))
        for week in range(1, 6):
            with freeze_time(MONDAY + timedelta(days=7 * week - 3)):
                begin = request.schedule_date + timedelta(days=7)
                self.env["resource.calendar.leaves"].create(
                    {
                        "name": "Off",
                        "resource_id": self.saw.resource_id.id,
                        "date_from": begin,
                        "date_to": begin + timedelta(minutes=30),
                    }
                )
                request.stage_id = self.done
                request = self.saw.pan_maintenance_ids.sorted("id")[-1]
                worked = self._worked(request.schedule_date, request.schedule_end)
                self.assertEqual(worked, 4 * 60)

    def test_repeat_over_a_weekend(self):
        """Friday 16 to Monday 9 is 2 hours. A month later that is a Monday: not 65 hours."""
        self.new.pan_confirmed = True
        with freeze_time("2035-01-01 07:00:00"):
            request = self._blocked(
                4 * 24 + 16,
                7 * 24 + 9,
                recurring_maintenance=True,
                repeat_unit="month",
            )
            request.stage_id = self.done
            following = self.saw.pan_maintenance_ids - request
            self.assertEqual(following.schedule_date, datetime(2035, 2, 5, 16))
            self.assertEqual(following.schedule_end, datetime(2035, 2, 6, 9))

    def _worked(self, start, end):
        """Minutes that the work center is open."""
        days = self.saw._get_work_days_data_batch(start, end, compute_leaves=False)
        return round(days[self.saw.id]["hours"] * 60)

    # -- nobody else writes down what is ours ---------------------------------------------------

    def test_time_off_of_somebody_else(self):
        """Any employee can make a request. It never gets hold of the time off of another."""
        Leave = self.env["resource.calendar.leaves"]
        with freeze_time("2034-12-28 08:00:00"):
            workorder = self._plan()
            blocked = self._blocked(12, 13)
            holiday = Leave.create(
                {
                    "name": "Holiday",
                    "calendar_id": self.hours.id,
                    "date_from": MONDAY + timedelta(days=2),
                    "date_to": MONDAY + timedelta(days=3),
                }
            )
            leaves = holiday | workorder.leave_id | blocked.pan_leave_id
            self.assertEqual(len(leaves), 3)
            before = leaves.read(["date_from", "date_to", "name", "resource_id"])
            model = self.env["maintenance.request"]
            for leave in leaves:
                for user in (self.clerk, self.planner, self.mechanic, self.env.user):
                    mine = {"name": "Mine", "user_id": user.id}
                    own = {
                        "pan_leave_id": leave.id,
                        "pan_done_date": MONDAY,
                        "pan_time_over": True,
                        "pan_hours": 9,
                        "pan_downtime_ids": [Command.create({"name": "x"})],
                    }
                    defaults = {f"default_{name}": own[name] for name in own}
                    requests = model.with_user(user).create({**mine, **own})
                    requests |= (
                        model.with_user(user).with_context(**defaults).create(mine)
                    )
                    requests.write({**own, "name": "Mine too"})
                    found = requests.sudo()
                    self.assertFalse(found.pan_leave_id)
                    self.assertFalse(found.pan_downtime_ids)
                    self.assertFalse(any(found.mapped("pan_done_date")))
                    self.assertFalse(any(found.mapped("pan_time_over")))
                    spec = {"pan_leave_id": {"fields": {"display_name": {}}}}
                    shown = model.with_user(user).onchange({**mine, **own}, [], spec)
                    self.assertFalse(shown["value"]["pan_leave_id"])
                    requests.sudo().unlink()
            request = self._blocked(14, 15, pan_leave_id=holiday.id)
            self.assertNotEqual(request.pan_leave_id, holiday)
            self.env.flush_all()
            self.env.invalidate_all()
            self.assertEqual(
                leaves.read(["date_from", "date_to", "name", "resource_id"]), before
            )

    def test_defaults_of_the_time_off(self):
        """A default in the context is for the request, not for its time off."""
        with freeze_time("2034-12-28 08:00:00"):
            request = self._request()
            request.with_context(
                default_calendar_id=self.env.company.resource_calendar_id.id,
                default_time_type="other",
            ).write({"pan_block_workcenter": True, "maintenance_type": "preventive"})
            self.assertEqual(request.pan_leave_id.calendar_id, self.hours)

    # -- the update --------------------------------------------------------------------------------

    def test_update_of_times(self):
        """An end that is over at the update is the end, as it was. What Odoo filled in is not."""
        with freeze_time("2025-01-06 13:00:00"):
            day = datetime(2025, 1, 6)
            noted, by_odoo, late, early = (
                self._request(
                    pan_workcenter_id=self.saw.copy().id,
                    pan_block_workcenter=True,
                    schedule_date=day + timedelta(hours=8),
                    schedule_end=day + timedelta(hours=8, minutes=minutes),
                )
                for minutes in (45, 60, 120, 600)
            )
            (late | early).stage_id = self.done
        requests = noted | by_odoo | late | early
        requests._pan_keep({"pan_time_over": False})
        self._update("19.0.1.3.0", "19.0.1.1.0")
        self.assertEqual(requests.mapped("pan_time_over"), [True, False, True, False])
        with freeze_time("2025-01-07 09:00:00"):
            noted.stage_id = self.done
            minutes = requests.mapped(lambda r: r.pan_downtime_ids.duration)
        self.assertEqual(minutes, [45, 60, 120, 240])
        # From the version that took the hour of Odoo for typed.
        requests._pan_keep({"pan_time_over": True})
        by_odoo._pan_keep(
            {"stage_id": self.done.id, "pan_done_date": day + timedelta(hours=11)}
        )
        holiday = self.env["resource.calendar.leaves"].create(
            {
                "name": "Holiday",
                "calendar_id": self.hours.id,
                "date_from": MONDAY,
                "date_to": MONDAY + timedelta(days=1),
            }
        )
        early._pan_keep({"pan_leave_id": holiday.id})
        self._update("19.0.1.3.0", "19.0.1.2.0")
        self.assertEqual(requests.mapped("pan_time_over"), [True, False, True, True])
        self.assertEqual(by_odoo.pan_downtime_ids.duration, 180)
        self.assertFalse(early.pan_leave_id)
        self.assertTrue(holiday.exists())
