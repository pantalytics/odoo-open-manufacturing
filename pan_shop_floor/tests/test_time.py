# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from datetime import timedelta

from odoo import fields
from odoo.tests import tagged

from .common import ShopFloorCommon


@tagged("post_install", "-at_install")
class TestTime(ShopFloorCommon):
    def setUp(self):
        super().setUp()
        self.order = self._order()
        self.saw, self.paint = self.order.workorder_ids

    def test_home_and_list(self):
        home = self.floor().home()
        center = next(c for c in home["workcenters"] if c["id"] == self.saw_center.id)
        self.assertEqual((center["ready"], center["progress"]), (1, 0))
        self.assertFalse(home["sign_in"])
        second = self._order()
        self.ok(second.workorder_ids[0], "start")
        orders = self.floor().orders(self.saw_center.id)["orders"]
        self.assertEqual(
            [o["id"] for o in orders], [second.workorder_ids[0].id, self.saw.id]
        )
        self.assertEqual(orders[0]["running"][0]["user"], self.operator.id)

    def test_start_pause_start(self):
        self.ok(self.saw, "start")
        self.ok(self.saw, "start")
        self.assertEqual(self.saw.state, "progress")
        self.assertEqual(len(self.saw.time_ids), 1)
        self.ok(self.saw, "pause")
        self.ok(self.saw, "pause")
        self.assertTrue(self.saw.time_ids.date_end)
        self.ok(self.saw, "start")
        self.assertEqual(len(self.saw.time_ids), 2)

    def test_time_of_the_tap(self):
        """No network for ten minutes: started twenty minutes ago, paused ten minutes ago."""
        now = fields.Datetime.now()
        self.ok(self.saw, "start", age=1200)
        self.assertAlmostEqual(
            self.saw.time_ids.date_start,
            now - timedelta(seconds=1200),
            delta=timedelta(seconds=5),
        )
        self.ok(self.saw, "pause", age=600)
        self.assertAlmostEqual(self.saw.duration, 10, delta=0.2)
        # The next start cannot be before that pause.
        self.ok(self.saw, "start", age=900)
        self.assertGreaterEqual(
            max(self.saw.time_ids.mapped("date_start")),
            min(self.saw.time_ids.filtered("date_end").mapped("date_end")),
        )

    def test_nonsense_age(self):
        self.ok(self.saw, "start", age=10**9)
        self.assertGreater(
            self.saw.time_ids.date_start,
            fields.Datetime.now() - timedelta(days=1, minutes=1),
        )
        for age in (-50, "x", None, float("nan"), True):
            self.ok(self.paint, "start", age=age)

    def test_time_beyond_the_expected(self):
        """Odoo splits the time over the expected in two; the cut has to keep the sum."""
        self.saw.duration_expected = 5
        self.ok(self.saw, "start", age=1800)
        self.ok(self.saw, "pause", age=600)
        self.assertAlmostEqual(self.saw.duration, 20, delta=0.3)

    def test_other_user_keeps_working(self):
        self.ok(self.saw, "start")
        self.ok(self.saw, "start", user=self.operator_2)
        self.ok(self.saw, "pause")
        running = self.last["workorders"][0]["running"]
        self.assertEqual([r["user"] for r in running], [self.operator_2.id])

    def test_block(self):
        loss = self.env.ref("mrp.block_reason1")
        self.ok(self.saw, "start")
        self.refused("reason", self.saw, "block", reason=0)
        self.ok(self.saw, "block", reason=loss.id)
        self.assertEqual(self.saw_center.working_state, "blocked")
        self.assertEqual(
            self.last["workorders"][0]["workcenter"]["blocked_by"], loss.name
        )
        self.assertFalse(self.saw.time_ids.filtered(lambda t: not t.date_end))
        self.refused("blocked", self.saw, "start")
        self.refused("blocked", self.saw, "done", qty=5, seen=0)
        self.ok(self.saw, "unblock")
        self.ok(self.saw, "start")
        self.assertIn(loss.id, [r["id"] for r in self.floor().reasons()])

    def test_sent_twice(self):
        self.ok(self.saw, "start", uid="one")
        self.ok(self.saw, "pause", uid="two")
        again = self.tap(self.saw, "start", uid="one")
        self.assertTrue(again["ok"] and again["again"])
        self.assertEqual(len(self.saw.time_ids), 1)
        self.assertTrue(self.saw.time_ids.date_end, "it is not started again")
        other = self.tap(self.saw, "start", uid="one", user=self.operator_2)
        self.assertFalse(other["ok"], "a number of somebody else says nothing")

    def test_refused_does_not_stop_the_next(self):
        results = self.floor().run(
            [
                {"uid": "a", "kind": "start", "workorder": self.saw.id},
                {"uid": "b", "kind": "nonsense", "workorder": self.saw.id},
                {"uid": "c", "kind": "start", "workorder": 0},
                {"uid": "d", "kind": "pause", "workorder": self.saw.id},
            ]
        )["results"]
        self.assertEqual([r["ok"] for r in results], [True, False, False, True])

    def test_cancelled_in_the_office(self):
        self.order.action_cancel()
        self.assertIn("cancelled", self.refused("closed", self.saw, "start"))
