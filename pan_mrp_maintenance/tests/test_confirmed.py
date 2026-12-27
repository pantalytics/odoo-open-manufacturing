# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import importlib.util
from datetime import timedelta

from freezegun import freeze_time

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

    def test_update(self):
        """What blocked before the update blocks after it: every stage that is not done was confirmed."""
        stages = self.env["maintenance.stage"].search([])
        stages.pan_confirmed = False
        path = file_path(
            "pan_mrp_maintenance/migrations/19.0.1.1.0/post-migrate.py",
        )
        spec = importlib.util.spec_from_file_location("post_migrate", path)
        script = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(script)
        self.env.flush_all()
        script.migrate(self.env.cr, "19.0.1.0.0")
        self.env.invalidate_all()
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
            request = self._request(pan_block_workcenter=True, stage_id=self.new.id)
            self.assertFalse(request.schedule_date)
            request.stage_id = self.busy
            self.assertEqual(self._hours(request), (9, 10))
            request.schedule_date = False
            self.assertEqual(self._hours(request), (9, 10))
        with freeze_time("2035-01-01 20:00:00"):
            closed = self._request(pan_block_workcenter=True)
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
            self._request(pan_block_workcenter=True)
