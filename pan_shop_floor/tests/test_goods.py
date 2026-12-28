# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.tests import tagged

from .common import ShopFloorCommon


@tagged("post_install", "-at_install")
class TestGoods(ShopFloorCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Product = cls.env["product.product"].create
        cls.batch = Product({"name": "Paint", "is_storable": True, "tracking": "lot"})
        cls.pump = Product({"name": "Pump", "is_storable": True, "tracking": "serial"})
        cls.chair = Product({"name": "Chair", "is_storable": True})
        cls._bom(cls.batch)
        cls._bom(cls.pump)
        cls._bom(cls.chair, [(cls.glue, 1)])

    def _payload(self, workorder):
        return self.floor().workorder(workorder.id)

    def test_component_amount(self):
        order = self._order()
        saw = order.workorder_ids[0]
        move = order.move_raw_ids
        component = self._payload(saw)["components"][0]
        self.assertEqual((component["needed"], component["used"]), (10, 10))
        self.ok(saw, "component", move=move.id, qty=11, seen=10)
        self.assertEqual(self.last["workorders"][0]["components"][0]["used"], 11)
        self.refused("changed", saw, "component", move=move.id, qty=9, seen=10)
        self.ok(saw, "done", qty=5, seen=0)
        self.assertEqual(move.quantity, 11, "Done keeps the correction")

    def test_component_zero(self):
        order = self._order()
        saw, paint = order.workorder_ids
        self.ok(saw, "component", move=order.move_raw_ids.id, qty=0, seen=10)
        self.ok(saw, "done", qty=5, seen=0)
        self.ok(paint, "done", qty=5, seen=0)
        self.ok(paint, "close", yes=["consumption"])
        self.assertEqual(order.state, "done")
        self.assertEqual(
            self.quant._get_available_quantity(self.wood, self.stock), 1000
        )

    def test_component_of_another_order(self):
        order, other = self._order(), self._order()
        self.refused(
            "gone",
            order.workorder_ids[0],
            "component",
            move=other.move_raw_ids.id,
            qty=1,
            seen=10,
        )

    def test_component_lots(self):
        self.make.use_create_components_lots = False
        order = self._order(self.chair)
        saw, paint = order.workorder_ids
        move = order.move_raw_ids
        lots = self._payload(saw)["components"][0]["lots"]
        self.assertEqual([lot["picked"] for lot in lots], [False], "only reserved")
        ask = self.tap(saw, "done", qty=5, seen=0)
        self.assertEqual(ask["options"][0]["key"], "less")
        self.assertIn("0 of 5", ask["message"])
        self.refused("lot", saw, "component", move=move.id, qty=5, seen=0, lot="NO")
        self.ok(saw, "component", move=move.id, qty=2, seen=0, lot="G1")
        self.ok(saw, "component", move=move.id, qty=3, seen=0, lot="G2")
        self.refused("changed", saw, "component", move=move.id, qty=1, seen=0, lot="G2")
        ask = self.tap(saw, "component", move=move.id, qty=50, seen=3, lot="G2")
        self.assertEqual(ask["options"][0]["key"], "stock")
        self.ok(saw, "done", qty=5, seen=0)
        self.ok(paint, "done", qty=5, seen=0)
        self.ok(paint, "close")
        used = {line.lot_id.name: line.quantity for line in move.move_line_ids}
        self.assertEqual(used, {"G1": 2, "G2": 3})
        self.assertEqual(self.quant._get_available_quantity(self.glue, self.stock), 15)

    def test_lot_of_what_is_made(self):
        order = self._order(self.batch)
        saw, paint = order.workorder_ids
        self.ok(saw, "done", qty=5, seen=0)
        self.refused("lot", paint, "done", qty=5, seen=0)
        self.ok(paint, "lot", name="P1")
        self.refused("changed", paint, "lot", name="P2")
        self.ok(paint, "lot", name="P2", seen="P1")
        self.ok(paint, "done", qty=5, seen=0)
        self.ok(paint, "close")
        self.assertEqual(order.lot_producing_ids.name, "P2")
        self.assertEqual(order.move_finished_ids.lot_ids.name, "P2")

    def test_serial_numbers(self):
        order = self._order(self.pump, 3)
        saw, paint = order.workorder_ids
        self.ok(saw, "done", qty=3, seen=0)
        self.ok(paint, "lot", name="S1")
        self.refused("lot", paint, "lot", name="S1")
        self.refused("lot", paint, "done", qty=3, seen=0)
        self.ok(paint, "lot", generate=True)
        self.assertEqual(len(order.lot_producing_ids), 3)
        self.refused("lot", paint, "lot", name="S9")
        self.ok(paint, "done", qty=3, seen=0)
        self.ok(paint, "close")
        self.assertEqual(order.state, "done")
        self.assertEqual(self.quant._get_available_quantity(self.pump, self.stock), 3)
        other = self._order(self.pump, 1).workorder_ids[1]
        self.refused("lot", other, "lot", name="S1")

    def test_serial_number_by_mistake(self):
        """Taken off again, it can still be the number of another one."""
        one, two = (self._order(self.pump, 1).workorder_ids for _n in range(2))
        self.ok(one[0], "lot", name="S1")
        self.refused("lot", two[0], "lot", name="S1")
        self.ok(one[0], "lot", name="S1", remove=True)
        self.ok(two[0], "lot", name="S1")
        # A number that was in stock, or that the office made before the order, stays.
        old = self.env["stock.lot"].create({"name": "S2", "product_id": self.pump.id})
        self.quant._update_available_quantity(self.pump, self.stock, 1, lot_id=old)
        one.production_id.lot_producing_ids = old
        self.ok(one[0], "lot", name="S2", remove=True)
        self.assertTrue(old.exists())

    def test_serial_number_taken_off_after_done(self):
        """Every work order is done, then a number goes: the order does not close with one less."""
        saw, paint = self._order(self.pump, 2).workorder_ids
        self.ok(saw, "done", qty=2, seen=0)
        self.ok(paint, "lot", generate=True)
        self.ok(paint, "done", qty=2, seen=0)
        name = paint.production_id.lot_producing_ids[0].name
        self.ok(paint, "lot", name=name, remove=True)
        self.refused("lot", paint, "close")
        self.ok(paint, "lot", name=name)
        self.ok(paint, "close")
        self.assertEqual(paint.production_id.qty_produced, 2)

    def test_scrap(self):
        order = self._order()
        saw = order.workorder_ids[0]
        self.ok(saw, "scrap", product=self.wood.id, qty=3)
        scrap = saw.scrap_ids
        self.assertEqual((scrap.state, scrap.production_id), ("done", order))
        self.assertEqual(
            sum(
                self.quant._gather(self.wood, self.stock).mapped("quantity"),
            ),
            997,
        )
        said = self.refused("stock", saw, "scrap", product=self.wood.id, qty=5000)
        self.assertIn("Count it in Inventory first, then scrap it here.", said)
        self.assertEqual(len(saw.scrap_ids), 1)
        self.refused("gone", saw, "scrap", product=self.table.id, qty=1)
        self.refused("number", saw, "scrap", product=self.wood.id, qty=0)
        self.assertEqual(len(self._payload(saw)["components"]), 1)

    def _left(self, product, lot=None):
        quants = self.quant._gather(product, self.stock, lot_id=lot)
        return sum(
            quants.filtered(lambda q: not lot or q.lot_id == lot).mapped("quantity")
        )

    def test_only_what_was_scanned(self):
        """Odoo set four serial numbers aside, one was scanned: that one is used and no other."""
        serials = self.env["stock.lot"].create(
            [{"name": f"P{i}", "product_id": self.pump.id} for i in range(4)]
        )
        for lot in serials:
            self.quant._update_available_quantity(self.pump, self.stock, 1, lot_id=lot)
        self._bom(self.chair, [(self.pump, 4)], sequence=-1)
        order = self._order(self.chair, 1)
        saw, paint = order.workorder_ids
        move = order.move_raw_ids
        self.assertEqual(len(move.move_line_ids), 4, "all reserved")
        self.ok(saw, "component", move=move.id, qty=1, seen=0, lot="P2")
        component = self._payload(saw)["components"][0]
        self.assertEqual(component["used"], 1)
        ask = self.tap(saw, "done", qty=1, seen=0)
        self.assertIn("1 of 4", ask["message"])
        self.ok(saw, "done", qty=1, seen=0, yes=["less"])
        self.ok(paint, "done", qty=1, seen=0)
        # Until the order is closed another one can be scanned, also when the work is done.
        self.ok(saw, "component", move=move.id, qty=1, seen=0, lot="P3")
        ask = self.tap(paint, "close")
        self.assertEqual(ask["options"][0]["key"], "consumption", "less was answered")
        self.ok(paint, "close", yes=["consumption"])
        self.assertEqual(order.state, "done")
        self.assertEqual(sorted(move.move_line_ids.lot_id.mapped("name")), ["P2", "P3"])
        self.assertEqual([self._left(self.pump, lot) for lot in serials], [1, 1, 0, 0])

    def test_scrap_of_a_lot_that_was_scanned(self):
        """The rest of the lot stays scanned; what another order scanned of it is not there twice."""
        first, second = self._order(self.chair), self._order(self.chair)
        saw, move = first.workorder_ids[0], first.move_raw_ids
        self.ok(saw, "component", move=move.id, qty=5, seen=0, lot="G1")
        self.ok(saw, "scrap", product=self.glue.id, lot="G1", qty=2)
        self.assertEqual(self._payload(saw)["components"][0]["used"], 5)
        self.ok(saw, "scrap", product=self.glue.id, lot="G1", qty=4)
        self.assertEqual(self._payload(saw)["components"][0]["used"], 4, "4 are left")
        ask = self.tap(
            second.workorder_ids[0],
            "component",
            move=second.move_raw_ids.id,
            qty=1,
            seen=0,
            lot="G1",
        )
        self.assertEqual(ask["options"][0]["key"], "stock", "4 are in the other order")

    def test_a_component_without_its_lot(self):
        order = self._order(self.chair)
        saw = order.workorder_ids[0]
        order.move_raw_ids.move_line_ids.write({"lot_id": False, "picked": True})
        self.refused("component", saw, "done", qty=5, seen=0, yes=["less"])

    def test_components_without_operation(self):
        """The default of a bill of materials: they are at the last work order, and nowhere else."""
        order = self._order(self.shelf)
        saw, paint = order.workorder_ids
        self.assertFalse(order.move_raw_ids.workorder_id)
        self.assertFalse(self._payload(saw)["components"])
        wood, glue = order.move_raw_ids.sorted(lambda m: m.has_tracking != "none")
        shown = self._payload(paint)["components"]
        self.assertEqual([one["id"] for one in shown], (wood | glue).ids)
        self.ok(saw, "done", qty=4, seen=0)
        self.ok(paint, "component", move=wood.id, qty=9, seen=8)
        self.assertEqual(self.tap(paint, "done", qty=4, seen=0)["code"], "ask")
        self.ok(paint, "component", move=glue.id, qty=4, seen=0, lot="G2")
        self.ok(paint, "done", qty=4, seen=0)
        self.ok(paint, "close", yes=["consumption", "no_backorder"])
        self.assertEqual(order.state, "done")
        self.assertEqual(self._left(self.wood), 991)
        self.assertEqual([self._left(self.glue, lot) for lot in self.lots], [10, 6])

    def test_components_of_a_cancelled_work_order(self):
        order = self._order()
        saw, paint = order.workorder_ids
        saw.action_cancel()
        self.assertEqual(len(self._payload(paint)["components"]), 1)

    def test_scrap_of_a_serial_number(self):
        lot = self.env["stock.lot"].create({"name": "S7", "product_id": self.pump.id})
        self.quant._update_available_quantity(self.pump, self.stock, 1, lot_id=lot)
        self._bom(self.chair, [(self.pump, 1)], sequence=-1)
        order = self._order(self.chair, 1)
        saw = order.workorder_ids[0]
        self.ok(saw, "component", move=order.move_raw_ids.id, qty=1, seen=0, lot="S7")
        serial = {"product": self.pump.id, "lot": "S7"}
        self.refused("number", saw, "scrap", qty=2, **serial)
        self.ok(saw, "scrap", qty=1, **serial)
        component = self.last["workorders"][0]["components"][0]
        self.assertEqual((component["scrapped"], component["used"]), (1, 0))
        self.refused("stock", saw, "scrap", qty=1, **serial)
        self.assertEqual(self._left(self.pump, lot), 0)
        ask = self.tap(saw, "done", qty=1, seen=0)
        self.assertEqual(ask["options"][0]["key"], "less", "it is not in the product")
