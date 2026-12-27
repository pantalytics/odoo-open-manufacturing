# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.tests import tagged

from .common import ShopFloorCommon


@tagged("post_install", "-at_install")
class TestAdd(ShopFloorCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Product = cls.env["product.product"].create
        cls.screw = Product({"name": "Screw", "is_storable": True, "barcode": "SCREW"})
        cls.chip = Product({"name": "Chips", "is_storable": True})
        cls.meter = Product(
            {"name": "Meter", "is_storable": True, "tracking": "serial"}
        )
        cls.quant._update_available_quantity(cls.screw, cls.stock, 100)
        cls.varnish_center = cls.env["mrp.workcenter"].create({"name": "Varnish"})
        cls.env.ref("base.group_user")._apply_group(
            cls.env.ref("mrp.group_mrp_byproducts")
        )

    # -- components ----------------------------------------------------------------------------

    def test_component(self):
        order = self._order()
        saw, paint = order.workorder_ids
        self.ok(paint, "add_component", product=self.screw.id, qty=7)
        shown = self.floor().workorder(paint.id)["components"]
        self.assertEqual([(c["product"], c["used"]) for c in shown], [("Screw", 7)])
        self.assertEqual(self.on_hand(self.screw), 100, "it leaves with the order")
        self.ok(saw, "done", qty=5, seen=0)
        self.ok(paint, "done", qty=5, seen=0)
        ask = self.tap(paint, "close")
        self.assertIn("Screw: 7 instead of 0", ask["message"])
        self.ok(paint, "close", yes=["consumption"])
        self.assertEqual(self.on_hand(self.screw), 93)
        self.assertEqual(self.on_hand(self.wood), 990)

    def test_component_that_was_planned_too(self):
        order = self._order()
        saw, paint = order.workorder_ids
        self.ok(saw, "add_component", product=self.wood.id, qty=3)
        self.assertEqual(sorted(order.move_raw_ids.mapped("quantity")), [3, 10])
        self.ok(saw, "done", qty=4, seen=0)
        self.ok(paint, "done", qty=4, seen=0)
        self.ok(paint, "close", yes=["consumption", "backorder"])
        self.assertEqual(self.on_hand(self.wood), 1000 - 8 - 3)
        rest = order.production_group_id.production_ids - order
        self.assertEqual(rest.move_raw_ids.mapped("product_uom_qty"), [2])
        self.finish(rest, 1)
        self.assertEqual(self.on_hand(self.wood), 1000 - 10 - 3)

    def test_component_with_a_lot(self):
        order = self._order()
        saw = order.workorder_ids[0]
        self.refused("lot", saw, "add_component", product=self.glue.id, qty=2)
        ask = self.tap(saw, "add_component", product=self.glue.id, qty=20, lot="G2")
        self.assertEqual(ask["options"][0]["key"], "stock")
        self.assertEqual(len(order.move_raw_ids), 1, "nothing of what was refused")
        self.ok(saw, "add_component", product=self.glue.id, qty=2, lot="G2")
        self.finish(order, 5, "consumption")
        self.assertEqual(self.on_hand(self.glue, self.lots[0]), 10)
        self.assertEqual(self.on_hand(self.glue, self.lots[1]), 8)

    def test_component_taken_off(self):
        order = self._order()
        saw = order.workorder_ids[0]
        self.ok(saw, "add_component", product=self.screw.id, qty=2)
        move = order.move_raw_ids.filtered("additional")
        self.ok(saw, "component", move=move.id, qty=5, seen=2)
        self.ok(saw, "component", move=move.id, qty=0, seen=5)
        self.assertFalse(move.exists())
        self.finish(order, 5)
        self.assertEqual(self.on_hand(self.screw), 100)

    def test_the_only_component_taken_off(self):
        order = self.env["mrp.production"].create(
            {"product_id": self.table.id, "bom_id": False, "product_qty": 2}
        )
        order.action_confirm()
        self.ok(order, "add_component", product=self.screw.id, qty=2)
        move = order.move_raw_ids
        self.ok(order, "component", move=move.id, qty=0, seen=2)
        self.assertEqual(order.state, "progress")
        self.ok(order, "add_component", product=self.screw.id, qty=3)
        self.ok(order, "close", qty=2)
        self.assertEqual(self.on_hand(self.screw), 97)
        self.assertEqual(self.on_hand(self.table), 2)

    def test_a_kit_becomes_its_parts(self):
        kit = self.env["product.product"].create({"name": "Set"})
        self.env["mrp.bom"].create(
            {
                "product_tmpl_id": kit.product_tmpl_id.id,
                "type": "phantom",
                "bom_line_ids": [
                    (0, 0, {"product_id": self.screw.id, "product_qty": 4}),
                    (0, 0, {"product_id": self.glue.id, "product_qty": 1}),
                ],
            }
        )
        order = self._order()
        saw, paint = order.workorder_ids
        self.ok(saw, "add_component", product=kit.id, qty=2)
        added = order.move_raw_ids.filtered("additional")
        self.assertEqual(
            {m.product_id: m.product_uom_qty for m in added},
            {self.screw: 8, self.glue: 2},
        )
        self.assertEqual(self.tap(saw, "done", qty=5, seen=0)["code"], "ask")
        glue = added.filtered(lambda m: m.product_id == self.glue)
        self.ok(saw, "component", move=glue.id, qty=2, seen=0, lot="G1")
        self.finish(order, 5, "consumption")
        self.assertEqual(self.on_hand(self.screw), 92)
        self.assertEqual(self.on_hand(self.glue, self.lots[0]), 8)

    def test_component_when_the_bill_is_strict(self):
        order = self._order()
        order.consumption = "strict"
        saw = order.workorder_ids[0]
        self.refused("strict", saw, "add_component", product=self.screw.id, qty=1)
        self.assertEqual(len(order.move_raw_ids), 1)

    def test_component_refused(self):
        order = self._order()
        saw = order.workorder_ids[0]
        service = self.env["product.product"].create({"name": "S", "type": "service"})
        for product in (service, self.table):
            self.refused("gone", saw, "add_component", product=product.id, qty=1)
        self.refused("number", saw, "add_component", product=self.screw.id, qty=0)
        self.refused("number", saw, "add_component", product=self.screw.id, qty=-1)
        order.action_cancel()
        self.refused("closed", saw, "add_component", product=self.screw.id, qty=1)

    def test_sent_twice_is_added_once(self):
        order = self._order()
        saw = order.workorder_ids[0]
        for _time in range(2):
            self.ok(saw, "add_component", uid="x", product=self.screw.id, qty=1)
        self.assertEqual(len(order.move_raw_ids), 2)

    def test_a_duplicate_is_an_order_of_its_own(self):
        order = self._order()
        saw = order.workorder_ids[0]
        self.ok(saw, "add_component", product=self.screw.id, qty=1)
        copy = order.copy()
        self.assertFalse(any(copy.move_raw_ids.mapped("additional")))
        self.assertFalse(copy.move_raw_ids.workorder_id & order.workorder_ids)

    def test_products(self):
        order = self._order()
        saw = order.workorder_ids[0]
        found = self.floor().products(saw.id, "SCREW")
        self.assertEqual([p["id"] for p in found], [self.screw.id])
        found = self.floor().products(saw.id, "Glue")
        glue = next(p for p in found if p["id"] == self.glue.id)
        self.assertEqual(
            {lot["name"]: lot["qty"] for lot in glue["lots"]}, {"G1": 10, "G2": 10}
        )
        self.assertEqual(self.floor().products(saw.id, ""), [])
        found = self.floor().products(saw.id, "Table")
        self.assertNotIn(self.table.id, [p["id"] for p in found], "not itself")

    # -- by-products ---------------------------------------------------------------------------

    def test_byproduct(self):
        order = self._order()
        saw, paint = order.workorder_ids
        self.ok(saw, "add_byproduct", product=self.chip.id, qty=3)
        shown = self.floor().workorder(saw.id)["byproducts"]
        self.assertEqual([(b["product"], b["qty"]) for b in shown], [("Chips", 3)])
        self.refused("changed", saw, "byproduct", move=shown[0]["id"], qty=4, seen=2)
        self.ok(saw, "byproduct", move=shown[0]["id"], qty=4, seen=3)
        self.ok(saw, "done", qty=3, seen=0)
        self.ok(paint, "done", qty=3, seen=0)
        self.assertEqual(self.on_hand(self.chip), 0)
        self.ok(paint, "close", yes=["backorder"])
        self.assertEqual(self.on_hand(self.chip), 4)
        self.assertEqual(self.on_hand(self.table), 3)
        rest = order.production_group_id.production_ids - order
        self.assertFalse(rest.move_byproduct_ids)
        self.finish(rest, 2)
        self.assertEqual(self.on_hand(self.chip), 4)

    def test_byproduct_with_a_serial_number(self):
        order = self._order()
        saw = order.workorder_ids[0]
        self.refused("lot", saw, "add_byproduct", product=self.meter.id, qty=1)
        self.refused(
            "number", saw, "add_byproduct", product=self.meter.id, qty=2, lot="M"
        )
        self.ok(saw, "add_byproduct", product=self.meter.id, qty=1, lot="M1")
        self.refused(
            "lot", saw, "add_byproduct", product=self.meter.id, qty=1, lot="M1"
        )
        self.finish(order, 5)
        lot = self.env["stock.lot"].search([("name", "=", "M1")])
        self.assertEqual(self.on_hand(self.meter, lot), 1)

    def test_a_serial_number_that_was_taken_off_is_free(self):
        order = self._order()
        saw = order.workorder_ids[0]
        for _time in range(2):
            self.ok(saw, "add_byproduct", product=self.meter.id, qty=1, lot="M1")
            move = order.move_byproduct_ids
            self.ok(saw, "byproduct", move=move.id, qty=0, seen=1)
        self.ok(saw, "add_byproduct", product=self.meter.id, qty=1, lot="M1")
        self.finish(order, 5)
        self.assertEqual(self.on_hand(self.meter), 1)

    def test_byproduct_taken_off_or_not_allowed(self):
        order = self._order()
        saw = order.workorder_ids[0]
        self.ok(saw, "add_byproduct", product=self.chip.id, qty=3)
        move = order.move_byproduct_ids
        self.ok(saw, "byproduct", move=move.id, qty=0, seen=3)
        self.finish(order, 5)
        self.assertEqual(self.on_hand(self.chip), 0)
        self.env.ref("base.group_user")._remove_group(
            self.env.ref("mrp.group_mrp_byproducts")
        )
        saw = self._order().workorder_ids[0]
        self.assertFalse(self.floor().workorder(saw.id)["can_add_byproduct"])
        self.refused("byproduct", saw, "add_byproduct", product=self.chip.id, qty=1)

    # -- work orders ---------------------------------------------------------------------------

    def _add(self, workorder, after=None, name="Varnish", **values):
        order = workorder.production_id
        before = order.workorder_ids
        self.ok(
            workorder,
            "add_workorder",
            name=name,
            workcenter=self.varnish_center.id,
            after=(after or workorder).id,
            **values,
        )
        return order.workorder_ids - before

    def test_workorder_in_between(self):
        order = self._order()
        saw, paint = order.workorder_ids
        new = self._add(saw, minutes=12)
        self.assertEqual(order.workorder_ids, saw + new + paint)
        self.assertEqual(new.duration_expected, 12)
        self.assertEqual(new.blocked_by_workorder_ids, saw)
        self.assertEqual(paint.blocked_by_workorder_ids, new)
        self.assertEqual(
            (saw.state, new.state, paint.state), ("ready", "blocked", "blocked")
        )
        self.ok(saw, "done", qty=5, seen=0)
        self.assertEqual((new.state, paint.state), ("ready", "blocked"))
        self.finish(order, 5)
        self.assertEqual(self.on_hand(self.wood), 990)
        self.assertEqual(self.on_hand(self.table), 5)

    def test_workorder_in_between_and_a_backorder(self):
        """What is left at each work order is that of the work order, not of the one that was made in its place."""
        order = self._order(quantity=10)
        saw, paint = order.workorder_ids
        new = self._add(saw)
        self.ok(saw, "done", qty=9, seen=0)
        self.ok(new, "done", qty=6, seen=0)
        self.ok(paint, "done", qty=4, seen=0)
        self.ok(paint, "close", yes=["backorder"])
        rest = order.production_group_id.production_ids - order
        self.assertEqual(
            rest.workorder_ids.mapped("name"), ["Sawing", "Varnish", "Painting"]
        )
        self.assertEqual(
            rest.workorder_ids.mapped("qty_reported_from_previous_wo"), [5, 2, 0]
        )
        saw, new, paint = rest.workorder_ids
        self.ok(saw, "done", qty=1, seen=0)
        self.ok(new, "done", qty=4, seen=0)
        self.ok(paint, "done", qty=6, seen=0)
        self.ok(paint, "close")
        self.assertEqual(self.on_hand(self.wood), 980)
        self.assertEqual(self.on_hand(self.table), 10)

    def test_one_more_than_asked_in_a_backorder(self):
        """2 painted and 1 varnished: the wood of both is used, though 1 came out."""
        order = self._order(self.shelf, 3)
        saw, paint = order.workorder_ids
        self._add(saw, after=paint)
        wood = self.on_hand(self.wood)
        answers = {"yes": ["less"]}
        for workorder in order.workorder_ids:
            self.ok(workorder, "done", qty=2, seen=0, **answers)
        self.ok(saw, "close", yes=["backorder", "consumption"])
        rest = order.production_group_id.production_ids - order
        first, second, third = rest.workorder_ids
        self.ok(first, "done", qty=1, seen=0)
        self.ok(second, "done", qty=2, seen=0, yes=["less", "more"])
        self.ok(third, "done", qty=1, seen=0)
        self.ok(third, "close", yes=["consumption"])
        self.assertEqual(wood - self.on_hand(self.wood), 8)

    def test_workorder_at_the_end_leaves_the_components(self):
        """Nobody says where the wood of a shelf is used: at the last one, and that is still the painting."""
        order = self._order(self.shelf)
        saw, paint = order.workorder_ids
        new = self._add(paint)
        self.assertEqual(order.move_raw_ids.workorder_id, paint)
        glue = order.move_raw_ids.filtered(lambda m: m.product_id == self.glue)
        self.ok(saw, "done", qty=5, seen=0)
        self.ok(paint, "component", move=glue.id, qty=5, seen=0, lot="G1")
        self.ok(paint, "done", qty=5, seen=0)
        self.ok(new, "done", qty=3, failed=2, seen=0)
        self.ok(new, "close", yes=["backorder", "consumption"])
        self.assertEqual(self.on_hand(self.wood), 990)
        self.assertEqual(self.on_hand(self.glue, self.lots[0]), 5)
        self.assertEqual(self.on_hand(self.shelf), 3)

    def test_workorder_after_everything_is_done(self):
        order = self._order(self.shelf)
        saw, paint = order.workorder_ids
        glue = order.move_raw_ids.filtered(lambda m: m.product_id == self.glue)
        self.ok(saw, "done", qty=5, seen=0)
        self.ok(paint, "component", move=glue.id, qty=5, seen=0, lot="G1")
        self.ok(paint, "done", qty=5, seen=0)
        new = self._add(paint)
        self.refused("steps", paint, "close")
        self.assertEqual(new.state, "ready")
        self.ok(new, "done", qty=5, seen=0)
        self.ok(new, "close")
        self.assertEqual(self.on_hand(self.wood), 990)

    def test_workorder_refused(self):
        order = self._order()
        saw, paint = order.workorder_ids
        values = {"name": "x", "workcenter": self.varnish_center.id}
        self.refused(
            "title", saw, "add_workorder", **{**values, "name": " "}, after=saw.id
        )
        self.refused("gone", saw, "add_workorder", **values, after=0)
        self.refused("gone", saw, "add_workorder", name="x", after=saw.id)
        other = self._order().workorder_ids[0]
        self.refused("gone", saw, "add_workorder", **values, after=other.id)
        self.ok(saw, "done", qty=5, seen=0)
        self.ok(paint, "start")
        self.refused("changed", paint, "add_workorder", **values, after=saw.id)
        self.assertEqual(len(order.workorder_ids), 2)

    def test_workorder_with_dependencies(self):
        """Odoo only knows the links of operations; the backorder has that of the work order that was added too."""
        bom = self.table.bom_ids
        bom.allow_operation_dependencies = True
        one, two = bom.operation_ids
        two.blocked_by_operation_ids = one
        order = self._order()
        saw, paint = order.workorder_ids
        new = self._add(saw)
        self.assertEqual(new.blocked_by_workorder_ids, saw)
        self.assertEqual(paint.blocked_by_workorder_ids, new)
        for workorder in (saw, new, paint):
            self.ok(workorder, "done", qty=3, seen=0)
        self.ok(paint, "close", yes=["backorder"])
        rest = order.production_group_id.production_ids - order
        saw, new, paint = rest.workorder_ids
        self.assertEqual(new.blocked_by_workorder_ids, saw)
        self.assertEqual(paint.blocked_by_workorder_ids, new)
        self.assertEqual(
            (saw.state, new.state, paint.state), ("ready", "blocked", "blocked")
        )
        self.finish(rest, 2)
        self.assertEqual(self.on_hand(self.table), 5)

    def test_workorder_of_a_planned_order(self):
        order = self._order()
        order.button_plan()
        saw, paint = order.workorder_ids
        new = self._add(paint, minutes=30)
        self.assertGreaterEqual(new.date_start, paint.date_finished)
        self.assertTrue(new.date_finished)

    # -- another work center -------------------------------------------------------------------

    def test_move(self):
        order = self._order()
        saw = order.workorder_ids[0]
        self.ok(saw, "start")
        self.ok(saw, "move", to=self.varnish_center.id)
        self.assertEqual(saw.workcenter_id, self.varnish_center)
        self.assertTrue(all(saw.time_ids.mapped("date_end")), "nobody works there yet")
        self.assertEqual(saw.time_ids.workcenter_id, self.saw_center)
        self.assertIn(
            saw.id,
            [o["id"] for o in self.floor().orders(self.varnish_center.id)["orders"]],
        )
        self.ok(saw, "start")
        open_time = saw.time_ids.filtered(lambda t: not t.date_end)
        self.assertEqual(open_time.workcenter_id, self.varnish_center)
        self.finish(order, 5)

    def test_move_away_from_a_broken_machine(self):
        order = self._order()
        saw, paint = order.workorder_ids
        loss = self.env.ref("mrp.block_reason1")
        self.ok(saw, "block", reason=loss.id)
        self.ok(saw, "move", to=self.varnish_center.id)
        self.refused("blocked", paint, "move", to=self.saw_center.id)
        self.ok(saw, "done", qty=5, seen=0)
        self.refused("closed", saw, "move", to=self.paint_center.id)
        self.refused("gone", paint, "move", to=0)

    # -- notes ---------------------------------------------------------------------------------

    def test_note(self):
        order = self._order()
        saw, paint = order.workorder_ids
        self.refused("title", saw, "note", text="  ")
        self.ok(saw, "note", text="Knot in the <b>wood</b>")
        note = self.floor(self.operator_2).workorder(paint.id)["notes"][0]
        self.assertEqual(
            (note["text"], note["by"]), ("Knot in the <b>wood</b>", self.operator.name)
        )

    def test_places(self):
        order = self._order()
        names = [p["name"] for p in self.floor().places(order.workorder_ids[0].id)]
        self.assertIn("Varnish", names)
        self.assertTrue(self.floor().workorder(order.workorder_ids[0].id)["can_open"])
