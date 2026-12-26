# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.tests import tagged

from .common import ShopFloorCommon


@tagged("post_install", "-at_install")
class TestFinish(ShopFloorCommon):
    def test_all_the_way(self):
        order = self._order(quantity=10)
        saw, paint = order.workorder_ids
        self.ok(saw, "start")
        self.ok(saw, "done", qty=8, seen=0)
        self.assertEqual((saw.state, saw.qty_produced), ("done", 8))
        self.assertEqual(self.floor().workorder(saw.id)["state"], "done")
        self.assertEqual(self.floor().workorder(paint.id)["qty"], 8)
        self.assertEqual(self.tap(paint, "done", qty=10, seen=0)["code"], "ask")
        self.ok(paint, "done", qty=8, seen=0)
        orders = self.floor().orders(self.paint_center.id)["orders"]
        card = next(o for o in orders if o["id"] == paint.id)
        self.assertEqual(card["state"], "close")
        result = self.tap(paint, "close")
        self.assertEqual(result["code"], "ask")
        self.assertEqual(
            [o["key"] for o in result["options"]], ["backorder", "no_backorder"]
        )
        self.assertNotEqual(order.state, "done")
        self.ok(paint, "close", yes=["backorder"])
        self.assertEqual(order.state, "done")
        for product, left in ((self.table, 8), (self.wood, 1000 - 16)):
            quants = self.quant._gather(product, self.stock)
            self.assertEqual(sum(quants.mapped("quantity")), left)
        backorder = order.production_group_id.production_ids - order
        self.assertEqual(backorder.product_qty, 2)
        self.assertEqual(backorder.workorder_ids[0].state, "ready")
        self.assertIn("closed already", self.refused("closed", paint, "close"))

    def test_the_last_one_was_cancelled(self):
        saw, paint = self._order().workorder_ids
        paint.action_cancel()
        self.ok(saw, "done", qty=5, seen=0)
        self.assertEqual(self.floor().workorder(saw.id)["state"], "close")
        self.ok(saw, "close")
        self.assertEqual(self.floor().workorder(saw.id)["state"], "done")

    def test_no_backorder(self):
        order = self._order()
        saw, paint = order.workorder_ids
        self.ok(saw, "done", qty=4, seen=0)
        self.ok(paint, "done", qty=4, seen=0)
        self.ok(paint, "close", yes=["no_backorder"])
        self.assertEqual(order.state, "done")
        self.assertFalse(order.production_group_id.production_ids - order)

    def test_more_than_asked(self):
        order = self._order()
        saw = order.workorder_ids[0]
        self.assertEqual(self.tap(saw, "done", qty=6, seen=0)["code"], "ask")
        self.assertNotEqual(saw.state, "done")
        self.assertEqual(saw.qty_produced, 0, "nothing of it is booked")
        self.ok(saw, "done", qty=6, seen=0, yes=["more"])
        self.assertEqual(saw.qty_produced, 6)

    def test_more_than_came_in(self):
        """The saw counted 3, and there are 4: 4 come into stock."""
        order = self._order()
        saw, paint = order.workorder_ids
        self.ok(saw, "done", qty=3, seen=0)
        self.ok(paint, "done", qty=4, seen=0, yes=["more"])
        self.assertIn(
            "4 of 5", self.tap(paint, "close", yes=["consumption"])["message"]
        )
        self.ok(paint, "close", yes=["consumption", "no_backorder"])
        made = self.quant._gather(self.table, self.stock).mapped("quantity")
        self.assertEqual(sum(made), 4)

    def test_components_of_what_came_in(self):
        """Painting shows what 3 tables need when 3 were sawn, also after somebody started; and uses that."""
        order = self._order(self.shelf)
        saw, paint = order.workorder_ids
        wood, glue = order.move_raw_ids.sorted(lambda m: m.has_tracking != "none")
        self.ok(saw, "done", qty=3, seen=0)
        self.ok(paint, "start")
        shown = {
            one["id"]: one for one in self.floor().workorder(paint.id)["components"]
        }
        self.assertEqual((shown[wood.id]["used"], shown[wood.id]["picked"]), (6, False))
        self.assertEqual(shown[glue.id]["needed"], 3)
        self.ok(paint, "component", move=glue.id, qty=3, seen=0, lot="G1")
        self.ok(paint, "done", qty=2, failed=1, failed_to="scrap", seen=0)
        self.assertEqual(wood.quantity, 6)

    def test_nobody_timed_it(self):
        """Odoo books the expected time when the order is closed. That is not the time of the employee who closes it."""
        self.company.pan_shop_floor_sign_in = True
        ann = self.env["hr.employee"].create({"name": "Ann", "barcode": "ANN"})
        key = self.floor().sign_in(ann.barcode)["pass"]
        order = self._order()
        for workorder in order.workorder_ids:
            workorder.duration_expected = 30
            self.ok(workorder, "done", qty=5, seen=0, operator=key)
        self.ok(order.workorder_ids[1], "close", operator=key)
        times = order.workorder_ids.time_ids
        self.assertTrue(times)
        self.assertFalse(times.pan_employee_id)

    def test_amounts(self):
        saw = self._order().workorder_ids[0]
        for qty in (None, "5", -1, True, float("nan")):
            self.refused("number", saw, "done", qty=qty, seen=0)
        self.refused("number", saw, "done", qty=0, seen=0)
        self.ok(saw, "amount", qty=2, seen=0)
        self.assertEqual(saw.qty_produced, 2)

    def test_old_screen(self):
        """Another tablet changed the amount: this one is told, and does not win."""
        saw = self._order().workorder_ids[0]
        self.ok(saw, "amount", qty=2, seen=0, user=self.operator_2)
        message = self.refused("changed", saw, "amount", qty=3, seen=0)
        self.assertIn("2 Units", message)
        self.refused("changed", saw, "done", qty=5, seen=0)
        self.assertEqual((saw.qty_produced, saw.state), (2, "ready"))

    def test_done_by_somebody_else(self):
        saw = self._order().workorder_ids[0]
        self.ok(saw, "done", qty=5, seen=0, user=self.operator_2)
        message = self.refused("closed", saw, "done", qty=5, seen=0)
        self.assertIn(self.operator_2.name, message)

    def test_done_stops_the_time_at_the_tap(self):
        saw = self._order().workorder_ids[0]
        self.ok(saw, "start", age=1200)
        self.ok(saw, "done", qty=5, seen=0, age=600)
        self.assertAlmostEqual(saw.duration, 10, delta=0.2)

    def test_close_too_early(self):
        order = self._order()
        self.refused("steps", order.workorder_ids[0], "close")
        self.assertEqual(order.state, "confirmed")

    def test_consumption(self):
        for consumption, user, booked in (
            ("warning", self.operator, True),
            ("strict", self.operator, False),
            ("strict", self.boss, True),
        ):
            order = self._order()
            order.consumption = consumption
            saw, paint = order.workorder_ids
            move = order.move_raw_ids
            self.ok(saw, "component", move=move.id, qty=13, seen=10)
            self.ok(saw, "done", qty=5, seen=0)
            self.ok(paint, "done", qty=5, seen=0)
            result = self.tap(paint, "close", user=user)
            if booked:
                self.assertIn("13 instead of 10", result["message"])
                self.assertEqual(result["options"][0]["key"], "consumption")
            else:
                self.assertEqual(result["code"], "strict")
            result = self.tap(paint, "close", user=user, yes=["consumption"])
            self.assertEqual(result["ok"], booked, result)
            self.assertEqual(order.state == "done", booked)
            if booked:
                self.assertEqual(move.quantity, 13)

    def test_one_question_after_the_other(self):
        order = self._order()
        saw, paint = order.workorder_ids
        self.ok(saw, "component", move=order.move_raw_ids.id, qty=20, seen=10)
        self.ok(saw, "done", qty=5, seen=0)
        self.ok(paint, "done", qty=3, seen=0)
        self.assertEqual(self.tap(paint, "close")["options"][0]["key"], "backorder")
        ask = self.tap(paint, "close", yes=["backorder"])
        self.assertEqual(ask["options"][0]["key"], "consumption")
        self.assertIn("16 instead of 6", ask["message"], "4 go on with what was sawn")
        self.ok(paint, "close", yes=["consumption", "backorder"])
        self.assertEqual(order.state, "done")

    def test_two_of_ten_failed(self):
        order = self._order(quantity=10)
        saw, paint = order.workorder_ids
        self.ok(saw, "done", qty=8, failed=2, seen=0)
        self.assertEqual((saw.qty_produced, saw.pan_qty_failed), (8, 2))
        self.assertIn("2 Units failed at Sawing", order.message_ids[0].body)
        self.assertEqual(order.move_raw_ids.quantity, 20, "made of ten")
        self.assertEqual(self.floor().workorder(paint.id)["qty"], 8)
        self.ok(paint, "done", qty=8, seen=0)
        ask = self.tap(paint, "close")
        self.assertEqual(ask["options"][0]["key"], "backorder", "not the components")
        self.ok(paint, "close", yes=["no_backorder"])
        for product, left in ((self.table, 8), (self.wood, 980)):
            quants = self.quant._gather(product, self.stock)
            self.assertEqual(sum(quants.mapped("quantity")), left)

    def test_serial_numbers_of_what_failed(self):
        self.table.tracking = "serial"
        order = self._order(quantity=3)
        saw, paint = order.workorder_ids
        self.ok(saw, "done", qty=3, seen=0)
        self.ok(paint, "lot", generate=True)
        bad = order.lot_producing_ids[1]
        tap = {"qty": 2, "seen": 0, "failed": 1}
        self.refused("lot", paint, "done", **tap)
        self.assertEqual(self.tap(paint, "done", **tap | {"failed": 2})["code"], "ask")
        self.ok(paint, "done", **tap, failed_lots=[bad.name])
        self.assertEqual(len(order.lot_producing_ids), 2)
        self.assertNotIn(bad, order.lot_producing_ids)
        self.assertIn(bad.name, order.message_ids[0].body)
        self.ok(paint, "close", yes=["no_backorder"])
        self.assertEqual(self.quant._get_available_quantity(self.table, self.stock), 2)

    def test_byproducts_go_with_what_is_made(self):
        """Of each table 3 of dust: at the operation it comes from, or at none."""
        for step, made, failed in (
            (0, 4, 0),
            (1, 4, 0),
            (None, 4, 0),
            (0, 12, 0),
            (0, 8, 2),
        ):
            with self.subTest(step=step, made=made, failed=failed):
                dust = self.env["product.product"].create(
                    {"name": "Dust", "is_storable": True}
                )
                bom = self._bom(
                    self.table,
                    sequence=-1,
                    byproduct_ids=[(0, 0, {"product_id": dust.id, "product_qty": 3})],
                )
                if step is not None:
                    bom.byproduct_ids.operation_id = bom.operation_ids[step]
                order = self._order(quantity=10)
                self.assertEqual(order.bom_id, bom)
                saw, paint = order.workorder_ids
                self.ok(saw, "start")
                tap = {"qty": made, "failed": failed, "seen": 0, "yes": ["more"]}
                self.ok(saw, "done", **tap)
                self.ok(paint, "start")
                self.ok(paint, "done", **{**tap, "failed": 0})
                yes = ["consumption"] + ["backorder"] * (made < 10)
                self.ok(paint, "close", yes=yes)
                self.assertEqual(
                    self.quant._get_available_quantity(dust, self.stock), 3 * made
                )
                bom.active = False

    def test_byproduct_of_no_operation_goes_with_the_last(self):
        """4 counted at the first and 5 at the last: 5 were made, and so is what comes with them."""
        dust = self.env["product.product"].create({"name": "Dust", "is_storable": True})
        self._bom(
            self.table,
            sequence=-1,
            byproduct_ids=[(0, 0, {"product_id": dust.id, "product_qty": 3})],
        )
        order = self._order()
        saw, paint = order.workorder_ids
        self.ok(saw, "done", qty=4, seen=0)
        self.ok(paint, "done", qty=5, seen=0, yes=["more"])
        self.ok(paint, "close", yes=["consumption"])
        self.assertEqual(order.qty_produced, 5)
        self.assertEqual(self.quant._get_available_quantity(dust, self.stock), 15)

    def test_a_backorder_of_nothing(self):
        """Yes was said to a question that is not asked any more."""
        order = self._order()
        saw, paint = order.workorder_ids
        self.ok(saw, "done", qty=5, seen=0)
        self.ok(paint, "done", qty=5, seen=0)
        self.ok(paint, "close", yes=["backorder"])
        self.assertEqual(order.state, "done")
        self.assertFalse(order.production_group_id.production_ids - order)


@tagged("post_install", "-at_install")
class TestHalfway(ShopFloorCommon):
    """A backorder when the work orders are not equally far."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.lamp = cls.env["product.product"].create(
            {"name": "Lamp", "is_storable": True}
        )
        cls._bom(cls.lamp, [(cls.wood, 2), (cls.glue, 1)])

    def _rest(self, order):
        rest = order.production_group_id.production_ids.filtered(
            lambda o: o.state not in ("done", "cancel")
        )
        self.assertEqual(len(rest), 1)
        return rest, *rest.workorder_ids

    def _glue(self, order):
        return order.move_raw_ids.filtered(lambda m: m.product_id == self.glue)

    def _in_stock(self, product):
        return sum(self.quant._gather(product, self.stock).mapped("quantity"))

    def test_all_sawn_and_not_all_painted(self):
        """The 2 that were sawn go on: their wood and glue once, and nothing to saw."""
        order = self._order(self.lamp)
        saw, paint = order.workorder_ids
        glue = self._glue(order)
        self.ok(saw, "component", move=glue.id, lot="G1", qty=3, seen=0)
        self.ok(saw, "component", move=glue.id, lot="G2", qty=2, seen=0)
        self.ok(saw, "done", qty=5, seen=0)
        self.ok(paint, "done", qty=3, seen=0)
        ask = self.tap(paint, "close")
        self.assertEqual(ask["options"][0]["key"], "backorder", "and nothing else")
        self.ok(paint, "close", yes=["backorder"])
        self.assertEqual(self._in_stock(self.wood), 1000 - 6)
        self.assertEqual(self._glue(order).lot_ids.mapped("name"), ["G1"])
        rest, saw, paint = self._rest(order)
        self.assertEqual((saw.state, paint.state), ("cancel", "ready"))
        shown = self.floor().workorder(paint.id)
        self.assertEqual(shown["qty"], 2)
        self.assertEqual({c["used"] for c in shown["components"]}, {4, 2})
        self.ok(paint, "done", qty=1, seen=0)
        self.ok(paint, "close", yes=["backorder"])
        rest, saw, paint = self._rest(order)
        self.ok(paint, "done", qty=1, seen=0)
        self.ok(paint, "close")
        self.assertEqual(rest.state, "done")
        self.assertEqual(self._in_stock(self.lamp), 5)
        self.assertEqual(self._in_stock(self.wood), 1000 - 10)
        self.assertEqual(self._in_stock(self.glue), 20 - 5)

    def test_one_waits_between_them(self):
        """3 of 5 sawn and 2 painted: 2 to saw, 3 to paint."""
        order = self._order()
        saw, paint = order.workorder_ids
        self.ok(saw, "done", qty=3, seen=0)
        self.ok(paint, "done", qty=2, seen=0)
        self.ok(paint, "close", yes=["backorder"])
        self.assertEqual(self._in_stock(self.wood), 1000 - 4)
        rest, saw, paint = self._rest(order)
        self.assertEqual(self.floor().workorder(saw.id)["qty"], 2)
        self.ok(saw, "done", qty=2, seen=0)
        self.assertEqual(self.floor().workorder(paint.id)["qty"], 3)
        self.ok(paint, "done", qty=3, seen=0)
        self.ok(paint, "close")
        self.assertEqual(self._in_stock(self.table), 5)
        self.assertEqual(self._in_stock(self.wood), 1000 - 10)

    def test_no_backorder_of_what_is_halfway(self):
        order = self._order()
        saw, paint = order.workorder_ids
        self.ok(saw, "done", qty=5, seen=0)
        self.ok(paint, "done", qty=3, seen=0)
        ask = self.tap(paint, "close", yes=["no_backorder"])
        self.assertIn("10 instead of 6", ask["message"])
        self.ok(paint, "close", yes=["no_backorder", "consumption"])
        self.assertEqual(self._in_stock(self.wood), 1000 - 10)

    def test_failed_after_it_was_sawn(self):
        """What failed at painting has to be sawn again: Odoo leaves sawing out of the backorder."""
        order = self._order()
        saw, paint = order.workorder_ids
        self.ok(saw, "done", qty=5, seen=0)
        self.ok(paint, "done", qty=2, failed=2, seen=0)
        self.ok(paint, "close", yes=["backorder"])
        self.assertEqual(self._in_stock(self.wood), 1000 - 8, "one goes on")
        rest, saw, paint = self._rest(order)
        self.assertEqual((rest.product_qty, saw.state), (3, "ready"))
        self.assertEqual(self.floor().workorder(saw.id)["qty"], 2)
        self.ok(saw, "done", qty=2, seen=0)
        self.ok(paint, "done", qty=3, seen=0)
        self.ok(paint, "close")
        self.assertEqual(self._in_stock(self.table), 5)
        self.assertEqual(self._in_stock(self.wood), 1000 - 14)

    def test_one_sawn_extra(self):
        """6 sawn for 5, one of them failed at painting: nothing to saw again."""
        order = self._order()
        saw, paint = order.workorder_ids
        self.ok(saw, "done", qty=6, seen=0, yes=["more"])
        self.ok(paint, "done", qty=3, failed=1, seen=0)
        self.ok(paint, "close", yes=["backorder"])
        self.assertEqual(self._in_stock(self.wood), 1000 - 8)
        rest, saw, paint = self._rest(order)
        self.assertEqual((rest.product_qty, saw.state), (2, "cancel"))
        self.ok(paint, "done", qty=2, seen=0)
        self.ok(paint, "close")
        self.assertEqual(self._in_stock(self.wood), 1000 - 12)
