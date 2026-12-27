# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from datetime import timedelta

from odoo import fields
from odoo.tests import tagged

from .concurrent import ConcurrentCase


@tagged("post_install", "-at_install")
class TestConcurrent(ConcurrentCase):
    def setUp(self):
        super().setUp()
        with self.transaction() as env:
            self.start = fields.Datetime.now() - timedelta(hours=3)
            self.center = env["mrp.workcenter"].create({"name": self.name}).id
            self.stage = (
                env["maintenance.stage"]
                .create({"name": self.name, "sequence": 90, "pan_confirmed": True})
                .id
            )
        self.addCleanup(self._remove)

    def _remove(self):
        with self.transaction() as env:
            requests = env["maintenance.request"].search([("name", "=", self.name)])
            requests.unlink()
            center = env["mrp.workcenter"].browse(self.center)
            center.time_ids.unlink()
            center.unlink()
            env["maintenance.stage"].browse(self.stage).unlink()

    def _breakdown(self, env):
        env["maintenance.request"].create(
            {
                "name": self.name,
                "pan_workcenter_id": self.center,
                "stage_id": self.stage,
                "pan_block_workcenter": True,
                "schedule_date": self.start,
                "schedule_end": self.start + timedelta(hours=2),
            }
        )

    def _by_hand(self, env):
        env["mrp.workcenter.productivity"].create(
            {
                "workcenter_id": self.center,
                "loss_id": env.ref("mrp.block_reason0").id,
                "date_start": self.start,
            }
        )

    def _minutes(self):
        """What is down in the first two hours, added up."""
        until = self.start + timedelta(hours=2)
        with self.transaction() as env:
            times = env["mrp.workcenter"].browse(self.center).time_ids
            return sum(
                (min(time.date_end or until, until) - time.date_start).total_seconds()
                / 60
                for time in times
            )

    def test_two_breakdowns(self):
        self.assertEqual(self.together(self._breakdown, self._breakdown), [None, None])
        self.assertEqual(self._minutes(), 120)

    def test_breakdown_and_block_by_hand(self):
        self.assertEqual(self.together(self._breakdown, self._by_hand), [None, None])
        self.assertEqual(self._minutes(), 120)

    def test_two_without_a_time(self):
        def plan(env):
            env["maintenance.request"].create(
                {
                    "name": self.name,
                    "pan_workcenter_id": self.center,
                    "stage_id": self.stage,
                    "pan_block_workcenter": True,
                    "maintenance_type": "preventive",
                }
            )

        self.assertEqual(self.together(plan, plan), [None, None])
        with self.transaction() as env:
            first, second = env["maintenance.request"].search(
                [("name", "=", self.name)], order="schedule_date"
            )
            self.assertLessEqual(first.schedule_end, second.schedule_date)
