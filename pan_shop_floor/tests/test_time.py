# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from datetime import timedelta
from unittest.mock import patch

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
            self.ok(self.paint, "start", age=age, yes=["both"])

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

    def test_late_block_with_a_colleague_on_two_orders(self):
        """The block of ten minutes ago ends the first; what was started after it goes on until the block arrives."""
        second = self._order().workorder_ids[0]
        self.ok(self.saw, "start", user=self.operator_2, age=1200)
        self.ok(second, "start", user=self.operator_2, age=300, yes=["both"])
        reason = self.env.ref("mrp.block_reason1").id
        self.ok(self.saw, "block", reason=reason, age=600)
        self.assertAlmostEqual(self.saw.duration, 10, delta=0.2)
        self.assertAlmostEqual(second.duration, 5, delta=0.2)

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

    def test_late_done_of_two_people(self):
        """Every mix of the expected time, how long it ran, how late the tap came in and when a colleague began."""
        for expected in (0, 5, 60):
            for worked in (1, 10, 90):
                for delay in (0, 30, 600):
                    for gap in (-5, 0, 0.5, 2):
                        with self.subTest(
                            expected=expected, worked=worked, delay=delay, gap=gap
                        ):
                            self._late_done(expected, worked, delay, gap)

    def _late_done(self, expected, worked, delay, gap):
        """`worked` minutes, Done tapped `delay` minutes ago; the colleague began `gap` minutes after that tap."""
        saw = self._order().workorder_ids[0]
        saw.duration_expected = expected
        self.ok(saw, "start", age=(worked + delay) * 60)
        colleague = min(delay - gap, worked + delay)
        if colleague >= 0:
            self.ok(saw, "start", age=colleague * 60, user=self.operator_2)
        self.ok(saw, "done", qty=5, seen=0, age=delay * 60)
        self.assertEqual(saw.state, "done")
        self.assertFalse(saw.time_ids.filtered(lambda t: not t.date_end))

        def minutes(user):
            times = saw.time_ids.filtered(lambda t: t.user_id == user)
            self.assertTrue(all(t.date_start <= t.date_end for t in times))
            return sum((t.date_end - t.date_start).total_seconds() / 60 for t in times)

        self.assertAlmostEqual(minutes(self.operator), worked, delta=0.1)
        if colleague >= 0:
            # Began before the tap: until the tap. After it: worked on, until now.
            expects = colleague - delay if colleague > delay else colleague
            if gap == 0 and minutes(self.operator_2) < 0.1:
                expects = 0  # in the same second: either is right
            self.assertAlmostEqual(minutes(self.operator_2), expects, delta=0.1)

    def test_late_pause_after_done_of_a_colleague(self):
        self.saw.duration_expected = 5
        self.ok(self.saw, "start", age=1800)
        self.ok(self.saw, "done", qty=5, seen=0, user=self.operator_2)
        self.ok(self.saw, "pause", age=1200)
        self.assertAlmostEqual(self.saw.duration, 10, delta=0.2)

    def test_start_on_a_second_order(self):
        second = self._order().workorder_ids[0]
        self.ok(self.saw, "start")
        ask = self.tap(second, "start")
        self.assertEqual([o["key"] for o in ask["options"]], ["pause_other", "both"])
        self.assertFalse(second.time_ids)
        self.ok(second, "start", yes=["pause_other"])
        self.assertTrue(self.saw.time_ids.date_end)
        self.ok(self.saw, "start", yes=["both"])
        self.assertEqual(self.last["workorders"][0]["elsewhere"][0]["id"], second.id)
        self.assertFalse(second.time_ids.date_end)

    def test_undo_a_start(self):
        self.ok(self.saw, "start")
        self.assertGreater(self.last["workorders"][0]["undo"], 100)
        self.ok(self.saw, "undo_start")
        self.assertFalse(self.saw.time_ids)
        self.assertEqual(self.saw.state, "ready")
        self.ok(self.saw, "start", age=150)
        self.assertEqual(self.last["workorders"][0]["undo"], 0)
        self.refused("late", self.saw, "undo_start")

    def test_what_runs_is_always_in_the_list(self):
        module = "odoo.addons.pan_shop_floor.models.shop_floor.LIMIT"
        orders = [self._order() for _i in range(4)]
        running = orders[-1].workorder_ids[0]
        starred = orders[-2].workorder_ids[0]
        done = orders[0].workorder_ids[0]
        self.ok(running, "start")
        orders[-2].priority = "1"
        orders[0].workorder_ids[1].action_cancel()
        self.ok(done, "done", qty=5, seen=0)
        with patch(module, 3):
            shown = self.floor().orders(self.saw_center.id)
            ids = [o["id"] for o in shown["orders"]]
            self.assertEqual(ids[:2], [running.id, done.id])
            self.assertIn(starred.id, ids)
            self.assertEqual(len(ids), 4)
            self.assertTrue(shown["more"])
            for search in (self.order.name, self.saw.barcode):
                found = self.floor().orders(self.saw_center.id, None, search)["orders"]
                self.assertEqual([o["id"] for o in found], [self.saw.id], search)
            found = self.floor().orders(self.saw_center.id, None, "table")["orders"]
            self.assertTrue(found)
            self.assertFalse(
                self.floor().orders(self.saw_center.id, None, "nothing")["orders"]
            )
