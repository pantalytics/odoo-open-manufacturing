# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from datetime import timedelta

from freezegun import freeze_time

from odoo.exceptions import UserError
from odoo.tests import tagged

from .test_maintenance import MONDAY, MaintenanceCase


@tagged("post_install", "-at_install")
class TestDowntime(MaintenanceCase):
    """A breakdown is Equipment Failure in the overall equipment effectiveness."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.failure = cls.env.ref("mrp.block_reason1")
        cls.material = cls.env.ref("mrp.block_reason0")

    def _broken(self, start=8, end=10, **values):
        return self._blocked(start, end, maintenance_type="corrective", **values)

    def _block(self, start, end=None, center=None, loss=None):
        """Blocked by hand."""
        return self.env["mrp.workcenter.productivity"].create(
            {
                "workcenter_id": (center or self.saw).id,
                "loss_id": (loss or self.material).id,
                "date_start": MONDAY + timedelta(hours=start),
                "date_end": end and MONDAY + timedelta(hours=end),
            }
        )

    def _down(self, center=None, by_hand=False):
        """What is booked for the work center, in hours from that Monday."""
        times = self.env["mrp.workcenter.productivity"].search(
            [
                ("workcenter_id", "=", (center or self.saw).id),
                ("pan_maintenance_id", "=" if by_hand else "!=", False),
            ],
            order="date_start",
        )
        return [
            tuple(
                (moment - MONDAY).total_seconds() / 3600
                for moment in (time.date_start, time.date_end)
            )
            for time in times
        ]

    def test_booked(self):
        with freeze_time("2035-01-01 08:30:00"):
            request = self._broken()
            time = request.pan_downtime_ids
            self.assertEqual(self._down(), [(8, 10)])
            self.assertEqual(time.loss_id, self.failure)
            self.assertEqual(time.duration, 120)
            self.assertEqual(time.company_id, self.company)
            self.assertEqual(self.saw.blocked_time, 2)
            request.name = "Blade and belt"
            self.assertEqual(request.pan_downtime_ids, time)
            self.assertEqual(time.description, "Blade and belt")

    def test_effectiveness(self):
        """6 hours of work and a breakdown of 2: 75%."""
        self._block(10, 16, loss=self.env.ref("mrp.block_reason7"))
        with freeze_time("2035-01-01 17:00:00"):
            self._broken()
            self.assertEqual(self.saw.oee, 75)

    def test_what_does_not_count(self):
        with freeze_time("2035-01-01 08:30:00"):
            self._blocked(8, 10)
            self._broken(stage_id=self.new.id)
            self._broken(archive=True)
            self._broken(pan_block_workcenter=False)
            self.assertFalse(self._down())

    def test_corrected(self):
        with freeze_time("2035-01-01 08:30:00"):
            request = self._broken()
            request.write({"schedule_date": MONDAY + timedelta(hours=7)})
            self.assertEqual(self._down(), [(7, 8)])
            request.schedule_end = MONDAY + timedelta(hours=11)
            self.assertEqual(self._down(), [(7, 11)])
            request.pan_workcenter_id = self.saw_2
            self.assertFalse(self._down())
            self.assertEqual(self._down(self.saw_2), [(7, 11)])
            request.pan_workcenter_id = self.saw
            request.maintenance_type = "preventive"
            self.assertFalse(self._down())
            request.maintenance_type = "corrective"
            request.pan_block_workcenter = False
            self.assertFalse(self._down())
            request.pan_block_workcenter = True
            request.stage_id = self.new
            self.assertFalse(self._down())
            request.stage_id = self.busy
            self.assertEqual(self._down(), [(7, 11)])
            request.archive_equipment_request()
            self.assertFalse(self._down())
            request.write({"archive": False, "stage_id": self.busy.id})
            self.assertEqual(self._down(), [(7, 11)])
            request.unlink()
            self.assertFalse(self._down())

    def test_finished(self):
        with freeze_time("2035-01-01 08:30:00"):
            request = self._broken()
        with freeze_time("2035-01-01 09:00:00"):
            request.stage_id = self.done
            self.assertEqual(self._down(), [(8, 9)])
        with freeze_time("2035-01-01 09:15:00"):
            request.name = "Blade and belt"
            self.assertEqual(self._down(), [(8, 9)], "finished at 9 and not later")
            request.stage_id = self.busy
            self.assertEqual(self._down(), [(8, 10)])
        with freeze_time("2035-01-03 09:00:00"):
            request.stage_id = self.done
            self.assertEqual(self._down(), [(8, 10)], "noted two days later")

    def test_never_confirmed(self):
        """From new to repaired in one go: it was broken all the same."""
        with freeze_time("2035-01-01 09:00:00"):
            request = self._broken(8, 10, stage_id=self.new.id)
            request.stage_id = self.done
            self.assertEqual(self._down(), [(8, 9)])

    def test_done_before_this_was_counted(self):
        with freeze_time("2035-01-01 09:00:00"):
            request = self._broken(stage_id=self.done.id)
            request.pan_done_date = False  # as every request from before the update
            request.name = "Blade and belt"
            self.assertFalse(self._down())

    def test_planned_for_later(self):
        """Nothing is down before it began. Finished before it began it never was."""
        with freeze_time("2035-01-01 07:00:00"):
            request, other = self._broken(8, 10), self._broken(11, 12)
            self.assertFalse(self._down())
        Request = self.env["maintenance.request"]
        with freeze_time("2035-01-01 08:30:00"):
            Request._pan_cron_downtime()
            Request._pan_cron_downtime()
            self.assertEqual(self._down(), [(8, 10)])
            other.stage_id = self.done
        with freeze_time("2035-01-01 17:00:00"):
            Request._pan_cron_downtime()
            self.assertEqual(self._down(), [(8, 10)])
            request.stage_id = self.done
            self.assertEqual(self._down(), [(8, 10)])

    def test_blocked_by_hand_first(self):
        """Still blocked: all of it is counted there. Unblocked: the rest is the request's."""
        with freeze_time("2035-01-01 08:30:00"):
            block = self._block(7.5)
            self.assertEqual(self.saw.working_state, "blocked")
            request = self._broken()
            self.assertFalse(self._down())
        with freeze_time("2035-01-01 09:00:00"):
            self.saw.unblock()
            self.assertEqual(self._down(), [(9, 10)])
            self.assertEqual(self._down(by_hand=True), [(7.5, 9)])
            self.assertEqual(self.saw.blocked_time, 2)  # from 8: closed before that
            block.unlink()
            self.assertEqual(self._down(), [(8, 10)])
        with freeze_time("2035-01-01 09:30:00"):
            request.stage_id = self.done
            self.assertEqual(self._down(), [(8, 9.5)])

    def test_blocked_by_hand_after(self):
        """In the middle of a breakdown: before it, after it, and once in all."""
        with freeze_time("2035-01-01 08:30:00"):
            request = self._broken(8, 12)
            block = self._block(9, 10)
            self.assertEqual(self._down(), [(8, 9), (10, 12)])
            self.assertEqual(self.saw.blocked_time, 4)
            block.date_end = MONDAY + timedelta(hours=11)
            self.assertEqual(self._down(), [(8, 9), (11, 12)])
            block.loss_id = self.env.ref("mrp.block_reason7")  # work, no block
            self.assertEqual(self._down(), [(8, 12)])
            block.loss_id = self.failure
            block.workcenter_id = self.saw_2
            self.assertEqual(self._down(), [(8, 12)])
            block.workcenter_id = self.saw
            request.unlink()
            self.assertFalse(self._down())
            self.assertEqual(self._down(by_hand=True), [(9, 11)])

    def test_two_breakdowns(self):
        with freeze_time("2035-01-01 09:30:00"):
            first, second = self._broken(8, 10), self._broken(9, 11)
            self.assertEqual(self._down(), [(8, 10), (10, 11)])
            first.archive_equipment_request()
            self.assertEqual(self._down(), [(9, 11)])
            second.unlink()
            self.assertFalse(self._down())

    def test_changed_on_the_request(self):
        with freeze_time("2035-01-01 08:30:00"):
            time = self._broken().pan_downtime_ids.with_user(self.planner)
            with self.assertRaises(UserError):
                time.date_end = MONDAY + timedelta(hours=9)
            with self.assertRaises(UserError):
                time.unlink()

    def test_mechanic(self):
        """Without rights on the time of Manufacturing."""
        with freeze_time("2035-01-01 08:30:00"):
            request = self._broken(user=self.mechanic)
            self.assertEqual(self._down(), [(8, 10)])
            request.with_user(self.mechanic).stage_id = self.done
            self.assertEqual(self._down(), [(8, 8.5)])
            request.with_user(self.mechanic).unlink()
            self.assertFalse(self._down())
