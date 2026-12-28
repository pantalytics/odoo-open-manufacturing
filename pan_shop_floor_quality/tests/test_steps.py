# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.addons.pan_quality.tests.common import pdf, png
from odoo.addons.pan_shop_floor.tests.common import ShopFloorCommon
from odoo.exceptions import AccessError, UserError
from odoo.tests import new_test_user, tagged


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

    def test_worksheet(self):
        saw = self._order().workorder_ids[0]
        self.assertFalse(self._steps(saw)[0]["worksheet"])
        self.point.write(
            {"worksheet_document": pdf("A", "B"), "worksheet_document_page": 2}
        )
        first = self._steps(saw)[0]["worksheet"]
        self.assertEqual(first["page"], 2)
        self.point.worksheet_document = pdf("C")
        second = self._steps(saw)[0]["worksheet"]
        self.assertNotEqual(first["url"], second["url"], "not the one in memory")

    def test_print_label(self):
        self.point.write({"test_type": "print_label", "test_report_type": "zpl"})
        saw = self._order().workorder_ids[0]
        step = self._steps(saw)[0]["id"]
        said = self.refused("error", saw, "step", step=step, result="pass")
        self.assertIn("print the label", said)
        action = self.floor().label(step)
        self.assertEqual(action["report_type"], "qweb-text")
        self.ok(saw, "step", step=step, result="pass")
        self.ok(saw, "done", qty=5, seen=0)
        self.assertTrue(self.floor().label(step), "print again")
        clerk = new_test_user(self.env, "sf_clerk", "stock.group_stock_user")
        with self.assertRaises(AccessError):
            self.floor(clerk).label(step)
        with self.assertRaisesRegex(UserError, "not there"):
            self.floor().label(-1)

    def test_failed_step_holds_back(self):
        saw = self._order().workorder_ids[0]
        step = self._steps(saw)[0]["id"]
        self.ok(saw, "step", step=step, measure=20, yes=["confirm_measure"])
        shown = self.last["workorders"][0]["steps"][0]
        self.assertEqual((shown["state"], shown["blocks"]), ("fail", True))
        self.refused("steps", saw, "done", qty=5, seen=0)
        self.ok(saw, "again", step=step)
        self.refused("changed", saw, "again", step=step)
        self.refused("changed", saw, "step", step=step, measure=10)
        again = self.last["workorders"][0]["steps"][0]["id"]
        self.ok(saw, "step", step=again, measure=10)
        self.ok(saw, "done", qty=5, seen=0)

    def test_measure_outside_the_limits_is_asked(self):
        saw = self._order().workorder_ids[0]
        step = self._steps(saw)[0]["id"]
        for yes in (None, [], ["correct_measure"], "confirm_measure"):
            result = self.tap(saw, "step", step=step, measure=20, yes=yes)
            self.assertEqual(result["code"], "ask", yes)
            self.assertEqual(
                [one["key"] for one in result["options"]],
                ["correct_measure", "confirm_measure"],
            )
        self.assertIn("You measured 20 mm", result["message"])
        shown = self._steps(saw)[0]
        self.assertEqual((shown["state"], shown["measure"]), ("none", None))
        self.ok(saw, "step", step=step, measure=10)
        self.assertEqual(self._steps(saw)[0]["state"], "pass")

    def test_measure_without_limits(self):
        """Who measures says whether it is good."""
        self.point.write({"tolerance_min": 0, "tolerance_max": 0})
        for result, measure in (("pass", 0), ("fail", 20)):
            saw = self._order().workorder_ids[0]
            step = self._steps(saw)[0]
            self.assertEqual((step["judged"], step["limits"]), (True, ""))
            self.refused("error", saw, "step", step=step["id"], measure=measure)
            self.ok(saw, "step", step=step["id"], measure=measure, result=result)
            shown = self._steps(saw)[0]
            self.assertEqual((shown["state"], shown["measure"]), (result, measure))

    def test_check_made_by_hand(self):
        """It is a step of the work order it was made for."""
        saw = self._order().workorder_ids[0]
        wizard = self.env["pan.quality.new.wizard"].with_user(self.operator)
        values = {"title": "Extra", "test_type": "measure", "norm_unit": "mm"}
        wizard.create({**values, "workorder_id": saw.id}).action_create()
        step = next(s for s in self._steps(saw) if s["title"] == "Extra")
        self.assertTrue(step["judged"])
        self.ok(saw, "step", step=step["id"], measure=4, result="pass")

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
        self.ok(
            saw,
            "step",
            step=step,
            measure=20,
            yes=["confirm_measure"],
            user=self.operator_2,
        )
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
        self.ok(saw, "step", step=step, measure=20, yes=["confirm_measure"])
        self.refused("error", saw, "location", step=step, location=self.stock.id)
        self.ok(saw, "location", step=step, location=location.id)
        self.ok(saw, "done", qty=5, seen=0)
        self.ok(paint, "done", qty=5, seen=0)
        self.ok(paint, "close")
        quants = self.quant._gather(self.table, location, strict=True)
        self.assertEqual(sum(quants.mapped("quantity")), 5)

    def test_worksheet_with_questions(self):
        questions = [
            (0, 0, {"name": "Clean"}),
            (
                0,
                0,
                {
                    "name": "Depth",
                    "answer_type": "measure",
                    "maximum": 2,
                    "unit": "mm",
                },
            ),
        ]
        template = self.env["pan.quality.template"].create(
            {"name": "Inspection", "question_ids": questions}
        )
        self.point.write({"test_type": "worksheet", "template_id": template.id})
        saw = self._order().workorder_ids[0]
        step = self._steps(saw)[0]
        self.assertEqual(
            [(q["name"], q["type"], q["limits"]) for q in step["questions"]],
            [("Clean", "pass_fail", ""), ("Depth", "measure", "0 to 2 mm")],
        )

        def answers(clean, depth):
            return [
                {"name": "Clean", "value": clean},
                {"name": "Depth", "value": depth},
            ]

        for wrong in (None, "x", answers("pass", None), answers("pass", "1")):
            self.refused("error", saw, "step", step=step["id"], answers=wrong)
        self.refused("error", saw, "step", step=step["id"], result="pass")
        said = self.refused(
            "ask", saw, "step", step=step["id"], answers=answers("pass", 3)
        )
        self.assertEqual(
            said, "Depth: You measured 3 mm and it should be between 0 mm and 2 mm."
        )
        self.assertEqual(self._steps(saw)[0]["state"], "none")
        self.ok(
            saw,
            "step",
            step=step["id"],
            answers=answers("pass", 3),
            yes=["confirm_measure"],
        )
        shown = self._steps(saw)[0]
        self.assertEqual((shown["state"], shown["blocks"]), ("fail", True))
        self.assertEqual(shown["questions"][1]["answer"], "3 mm")
        self.ok(saw, "again", step=step["id"])
        again = self._steps(saw)[0]["id"]
        self.ok(saw, "step", step=again, answers=answers("pass", 0))
        self.assertEqual(self._steps(saw)[0]["state"], "pass")
        self.ok(saw, "done", qty=5, seen=0)

    def test_failure_location_for_a_part(self):
        """Twice sent is once booked, and what the device says is checked."""
        location = self.env["stock.location"].create(
            {"name": "Rejected", "location_id": self.stock.id, "usage": "internal"}
        )
        self.point.failure_location_ids = location
        saw, paint = self._order().workorder_ids
        step = self._steps(saw)[0]["id"]
        self.ok(saw, "step", step=step, measure=20, yes=["confirm_measure"])
        self.assertEqual(
            self._steps(saw)[0]["failed_from"],
            {"total": 5, "unit": "Units", "digits": 2, "lots": []},
        )
        values = {"step": step, "location": location.id}
        for wrong in ({"quantity": 6}, {"quantity": "2"}, {"lots": {"X": 1}}):
            self.refused("error", saw, "location", **values, **wrong)
        self.ok(saw, "location", **values, quantity=2)
        self.ok(saw, "location", **values, quantity=2)
        self.assertIn("2 Units", self._steps(saw)[0]["location"])
        self.ok(saw, "done", qty=5, seen=0)
        self.ok(paint, "done", qty=5, seen=0)
        self.ok(paint, "close")
        count = {}
        for quant in self.env["stock.quant"].search(
            [("product_id", "=", self.table.id), ("location_id.usage", "=", "internal")]
        ):
            count[quant.location_id] = count.get(quant.location_id, 0) + quant.quantity
        self.assertEqual(count, {self.stock: 3, location: 2})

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
