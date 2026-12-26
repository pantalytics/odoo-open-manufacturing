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
        self.refused("component", saw, "done", qty=5, seen=0)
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
        ask = self.tap(saw, "scrap", product=self.wood.id, qty=5000)
        self.assertEqual(ask["options"][0]["key"], "stock")
        self.assertEqual(len(saw.scrap_ids), 1)
        self.refused("gone", saw, "scrap", product=self.table.id, qty=1)
        self.refused("number", saw, "scrap", product=self.wood.id, qty=0)
        self.assertEqual(len(self._payload(saw)["components"]), 1)
