# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.addons.pan_quality.tests.common import png
from odoo.addons.pan_shop_floor.tests.common import ShopFloorCommon
from odoo.tests import tagged


@tagged("post_install", "-at_install")
class TestSteps(ShopFloorCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.sawing = (
            cls.env["mrp.bom"]
            .search([("product_tmpl_id", "=", cls.table.product_tmpl_id.id)])
            .operation_ids[0]
        )
        cls.point = cls._step(
            "Length", test_type="measure", tolerance_min=9, tolerance_max=11
        )

    @classmethod
    def _step(cls, title, **vals):
        return cls.env["pan.quality.point"].create(
            {"title": title, "operation_id": cls.sawing.id, **vals}
        )

    def _steps(self, workorder):
        return self.floor().workorder(workorder.id)["steps"]

    def test_all_types(self):
        self._step("Read", test_type="instructions", sequence=1, note="<p>Goggles</p>")
        self._step("Look", test_type="pass_fail", sequence=20)
        self._step("Photo", test_type="picture", sequence=30)
        saw = self._order().workorder_ids[0]
        steps = self._steps(saw)
        self.assertEqual(
            [s["title"] for s in steps], ["Read", "Length", "Look", "Photo"]
        )
        self.assertIn("Goggles", steps[0]["note"])
        read, length, look, photo = (s["id"] for s in steps)
        self.ok(saw, "step", step=read)
        self.refused("error", saw, "step", step=length, result="pass")
        self.ok(saw, "step", step=length, measure=10.5)
        self.ok(saw, "step", step=look, result="pass")
        self.refused("steps", saw, "done", qty=5, seen=0)
        self.refused("error", saw, "step", step=photo, result="pass")
        self.ok(saw, "step", step=photo, picture=png().decode())
        steps = self.last["workorders"][0]["steps"]
        self.assertEqual({s["state"] for s in steps}, {"pass"})
        self.assertEqual(steps[1]["measure"], 10.5)
        self.ok(saw, "done", qty=5, seen=0)

    def test_failed_step_holds_back(self):
        saw = self._order().workorder_ids[0]
        step = self._steps(saw)[0]["id"]
        self.ok(saw, "step", step=step, measure=20)
        shown = self.last["workorders"][0]["steps"][0]
        self.assertEqual((shown["state"], shown["blocks"]), ("fail", True))
        self.refused("steps", saw, "done", qty=5, seen=0)
        self.ok(saw, "again", step=step)
        self.refused("changed", saw, "again", step=step)
        self.refused("changed", saw, "step", step=step, measure=10)
        again = self.last["workorders"][0]["steps"][0]["id"]
        self.ok(saw, "step", step=again, measure=10)
        self.ok(saw, "done", qty=5, seen=0)

    def test_step_again_after_done(self):
        """Every work order is done, then a step is asked again: the order waits for it."""
        saw, paint = self._order().workorder_ids
        step = self._steps(saw)[0]["id"]
        self.ok(saw, "step", step=step, measure=10)
        self.ok(saw, "done", qty=5, seen=0)
        self.ok(paint, "done", qty=5, seen=0)
        self.ok(saw, "again", step=step)
        said = self.refused("steps", paint, "close")
        self.assertIn(saw.name, said)
        self.ok(saw, "step", step=self._steps(saw)[0]["id"], measure=10)
        self.ok(paint, "close")
        self.assertEqual(paint.production_id.state, "done")

    def test_answered_by_somebody_else(self):
        saw = self._order().workorder_ids[0]
        step = self._steps(saw)[0]["id"]
        self.ok(saw, "step", step=step, measure=20, user=self.operator_2)
        message = self.refused("changed", saw, "step", step=step, measure=10)
        self.assertIn(self.operator_2.name, message)
        self.assertEqual(self._steps(saw)[0]["state"], "fail")

    def test_step_of_another_order(self):
        one, two = self._order().workorder_ids[0], self._order().workorder_ids[0]
        step = self._steps(two)[0]["id"]
        self.refused("gone", one, "step", step=step, measure=10)
        self.assertEqual(self._steps(two)[0]["state"], "none")

    def test_failure_location(self):
        location = self.env["stock.location"].create(
            {"name": "Rejected", "location_id": self.stock.id, "usage": "internal"}
        )
        self.point.failure_location_ids = location
        order = self._order()
        saw, paint = order.workorder_ids
        step = self._steps(saw)[0]["id"]
        self.ok(saw, "step", step=step, measure=20)
        self.refused("error", saw, "location", step=step, location=self.stock.id)
        self.ok(saw, "location", step=step, location=location.id)
        self.ok(saw, "done", qty=5, seen=0)
        self.ok(paint, "done", qty=5, seen=0)
        self.ok(paint, "close")
        quants = self.quant._gather(self.table, location, strict=True)
        self.assertEqual(sum(quants.mapped("quantity")), 5)

    def test_checks_of_the_order_are_at_the_end(self):
        self.point.active = False
        self.env["pan.quality.point"].create(
            {"title": "Final", "picking_type_ids": self.make.ids}
        )
        saw, paint = self._order().workorder_ids
        self.assertFalse(self._steps(saw))
        self.ok(saw, "done", qty=5, seen=0)
        final = self._steps(paint)
        self.assertEqual(final[0]["title"], "Final")
        self.refused("steps", paint, "done", qty=5, seen=0)
        self.ok(paint, "step", step=final[0]["id"], result="pass")
        self.ok(paint, "done", qty=5, seen=0)
        self.ok(paint, "close")

    def test_the_operator_is_on_the_check(self):
        self.company.pan_shop_floor_sign_in = True
        ann = self.env["hr.employee"].create(
            {"name": "Ann", "barcode": "B1", "company_id": self.company.id}
        )
        badge = self.floor().sign_in(badge="B1")["pass"]
        saw = self._order().workorder_ids[0]
        step = self._steps(saw)[0]["id"]
        self.ok(saw, "step", step=step, measure=10, operator=badge)
        check = self.env["pan.quality.check"].browse(step)
        self.assertEqual((check.employee_id, check.user_id), (ann, self.operator))
        self.assertEqual(self._steps(saw)[0]["by"], "Ann")

    def test_alert(self):
        saw = self._order().workorder_ids[0]
        self.refused("title", saw, "alert", title=" ")
        self.ok(saw, "alert", title="Crack", picture=png().decode())
        alert = self.env["pan.quality.alert"].search([("workorder_id", "=", saw.id)])
        self.assertEqual((alert.title, alert.product_id), ("Crack", self.table))
        self.refused("error", saw, "alert", title="x", picture="eHg=")

    def test_backorder_of_what_was_sawn(self):
        """The steps of sawing were done for all five: painting the last two does not ask them again. What failed after it
        is sawn again, with its steps."""
        for failed, state, steps in ((0, "cancel", []), (1, "ready", ["Length"])):
            order = self._order()
            saw, paint = order.workorder_ids
            self.ok(saw, "step", step=self._steps(saw)[0]["id"], measure=10)
            self.ok(saw, "done", qty=5, seen=0)
            self.ok(paint, "done", qty=3, failed=failed, seen=0)
            self.ok(paint, "close", yes=["backorder"])
            rest = order.production_group_id.production_ids - order
            saw, paint = rest.workorder_ids
            self.assertEqual(saw.state, state)
            self.assertEqual(rest.pan_check_ids.mapped("title"), steps)
            self.assertEqual([s["title"] for s in self._steps(saw)], steps)
            self.assertFalse(self._steps(paint))
            if steps:
                self.ok(saw, "step", step=self._steps(saw)[0]["id"], measure=10)
                self.ok(saw, "done", qty=1, seen=0)
            self.ok(paint, "done", qty=2, seen=0)
            self.ok(paint, "close")
            self.assertEqual(rest.state, "done")

    def test_an_order_without_work_orders(self):
        """Its checks are on the order itself, and hold back closing it."""
        box = self.env["product.product"].create({"name": "Box", "is_storable": True})
        self.env["mrp.bom"].create(
            {
                "product_tmpl_id": box.product_tmpl_id.id,
                "bom_line_ids": [
                    (0, 0, {"product_id": self.wood.id, "product_qty": 2})
                ],
            }
        )
        self.env["pan.quality.point"].create(
            {
                "title": "Closed well",
                "test_type": "pass_fail",
                "picking_type_ids": [(4, self.make.id)],
                "product_ids": [(4, box.id)],
            }
        )
        wood, order = self.on_hand(self.wood), self._order(box, 3)
        steps = self.floor().workorder(self.key(order))["steps"]
        self.assertEqual([step["title"] for step in steps], ["Closed well"])
        self.refused("steps", order, "close", qty=3)
        self.assertEqual(self.on_hand(self.wood), wood)
        self.ok(order, "alert", title="Scratched")
        self.assertEqual(order.pan_alert_ids.workorder_id.ids, [])
        self.ok(order, "step", step=steps[0]["id"], result="pass")
        self.ok(order, "close", qty=3)
        self.assertEqual(order.state, "done")
        self.assertEqual(self.on_hand(box), 3)
        self.assertEqual(self.on_hand(self.wood), wood - 6)

    def test_steps_after_an_undo(self):
        """What was answered stays answered, and Done asks for the rest again."""
        saw = self._order().workorder_ids[0]
        self.ok(saw, "step", step=self._steps(saw)[0]["id"], measure=10)
        self.ok(saw, "done", qty=5, seen=0)
        self.ok(saw, "undo_done")
        self.assertEqual([step["state"] for step in self._steps(saw)], ["pass"])
        self.ok(saw, "again", step=self._steps(saw)[0]["id"])
        self.refused("steps", saw, "done", qty=5, seen=0)
