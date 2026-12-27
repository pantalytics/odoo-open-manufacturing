# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.tests import tagged

from .common import ShopFloorCommon


@tagged("post_install", "-at_install")
class TestUndoDone(ShopFloorCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Product = cls.env["product.product"].create
        cls.pump = Product({"name": "Pump", "is_storable": True, "tracking": "serial"})
        cls._bom(cls.pump)

    def _can(self, workorder):
        return self.floor().workorder(workorder.id)["undo_done"]

    def test_as_if_it_was_not(self):
        order = self._order()
        saw, paint = order.workorder_ids
        self.ok(saw, "start")
        self.assertFalse(self._can(saw))
        self.ok(saw, "done", qty=3, failed=1, seen=0)
        minutes = saw.get_duration()
        self.assertTrue(self._can(saw))
        self.assertEqual(paint.state, "ready")
        self.ok(saw, "undo_done")
        self.assertEqual((saw.state, paint.state), ("progress", "blocked"))
        self.assertEqual((saw.qty_produced, saw.pan_qty_failed), (0, 0))
        self.assertFalse(self.floor().workorder(saw.id)["mine"], "no clock runs")
        self.assertEqual(saw.get_duration(), minutes, "and no time is lost")
        self.finish(order, 5)
        self.assertEqual(self.on_hand(self.wood), 990)
        self.assertEqual(self.on_hand(self.table), 5)

    def test_what_was_put_right_stays(self):
        order = self._order()
        saw = order.workorder_ids[0]
        move = order.move_raw_ids
        self.ok(saw, "component", move=move.id, qty=12, seen=10)
        self.ok(saw, "done", qty=5, seen=0)
        self.ok(saw, "undo_done")
        self.assertEqual(move.quantity, 12)
        self.ok(saw, "component", move=move.id, qty=10, seen=12)
        self.ok(saw, "done", qty=5, seen=0)
        self.ok(saw, "component", move=move.id, qty=11, seen=10)
        self.ok(saw, "undo_done")
        self.finish(order, 5, "consumption")
        self.assertEqual(self.on_hand(self.wood), 989)

    def test_lots_stay_and_failed_numbers_come_back(self):
        order = self._order(self.pump, 3)
        saw, paint = order.workorder_ids
        self.ok(paint, "lot", generate=True)
        names = order.lot_producing_ids.mapped("name")
        self.ok(saw, "done", qty=3, seen=0)
        self.ok(paint, "done", qty=2, failed=1, failed_lots=names[:1], seen=0)
        self.assertEqual(len(order.lot_producing_ids), 2)
        self.ok(paint, "undo_done")
        self.assertEqual(sorted(order.lot_producing_ids.mapped("name")), sorted(names))
        self.ok(paint, "done", qty=3, seen=0)
        self.ok(paint, "close")
        self.assertEqual(self.on_hand(self.pump), 3)
        self.assertEqual(self.on_hand(self.wood), 994)

    def test_only_the_last_one(self):
        order = self._order()
        saw, paint = order.workorder_ids
        self.ok(saw, "done", qty=5, seen=0)
        self.ok(paint, "done", qty=5, seen=0)
        self.refused("later", saw, "undo_done")
        self.ok(paint, "undo_done")
        self.ok(saw, "undo_done")
        self.refused("changed", saw, "undo_done")
        self.ok(saw, "done", qty=4, seen=0)
        self.ok(saw, "undo_done")

    def test_not_after_closing(self):
        order = self._order()
        self.finish(order, 5)
        paint = order.workorder_ids[1]
        self.assertFalse(self._can(paint))
        self.refused("closed", paint, "undo_done")
        self.assertEqual(self.on_hand(self.table), 5)
        self.assertEqual(self.on_hand(self.wood), 990)

    def test_not_what_the_office_did(self):
        order = self._order()
        saw = order.workorder_ids[0]
        saw.button_finish()
        self.refused("office", saw, "undo_done")
        self.assertEqual(saw.state, "done")

    def test_numbers_when_the_first_one_is_done_last(self):
        """What is made came out of the last work order, whichever is done last."""
        order = self._order(self.pump, 3)
        saw, paint = order.workorder_ids
        for name in ("P1", "P2"):
            self.ok(paint, "lot", name=name)
        self.ok(paint, "done", qty=2, seen=0)
        self.ok(saw, "done", qty=3, seen=0)
        self.ok(paint, "close", yes=["backorder"])
        self.assertEqual(self.on_hand(self.pump), 2)

    def test_the_amount_after_a_work_order_was_added(self):
        """The component of no operation keeps its place then, and what Done booked is not by hand."""
        order = self._order(self.shelf)
        saw, paint = order.workorder_ids
        glue = order.move_raw_ids.filtered(lambda m: m.product_id == self.glue)
        self.ok(saw, "done", qty=5, seen=0)
        self.ok(paint, "start")
        self.ok(paint, "component", move=glue.id, lot="G1", qty=3, seen=0)
        self.ok(paint, "done", qty=5, seen=0, yes=["less"])
        self.ok(
            paint,
            "add_workorder",
            name="Pack",
            workcenter=self.saw_center.id,
            after=paint.id,
        )
        self.ok(paint, "undo_done")
        self.ok(paint, "done", qty=3, seen=0)
        self.finish(order, 3, "no_backorder", "consumption")
        self.assertEqual(self.on_hand(self.wood), 994)

    def test_late(self):
        """An undo from a tablet without network is not for the Done that came after it."""
        order = self._order()
        saw = order.workorder_ids[0]
        self.ok(saw, "done", qty=3, seen=0)
        self.ok(saw, "undo_done", user=self.operator_2)
        self.ok(saw, "done", qty=5, seen=0, user=self.operator_2)
        self.refused("later", saw, "undo_done", age=600)
        self.assertEqual((saw.state, saw.qty_produced), ("done", 5))
        self.ok(saw, "undo_done")
        self.ok(saw, "done", qty=4, seen=0, age=600)
        self.ok(saw, "undo_done", age=590)
        self.assertNotEqual(saw.state, "done", "both were tapped without network")
