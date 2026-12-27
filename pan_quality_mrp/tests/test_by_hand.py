# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.exceptions import AccessError, UserError
from odoo.tests import Form, tagged

from .common import QualityMrpCommon


@tagged("post_install", "-at_install")
class TestByHand(QualityMrpCommon):
    def _form(self, document):
        document = document.with_user(self.operator)
        return Form.from_action(document.env, document.action_pan_create_check())

    def _create(self, form):
        action = form.save().action_create()
        return self.env["pan.quality.check"].browse(
            action["context"]["default_check_ids"]
        )

    def test_order(self):
        order = self._order()
        form = self._form(order)
        self.assertEqual(form.production_id, order)
        self.assertEqual(form.product_id, self.table)
        self.assertTrue(form.team_id)
        form.title = "Look"
        check = self._create(form)
        self.assertEqual((check.production_id, check.is_manual), (order, True))
        self.assertFalse(check.workorder_id)
        order.workorder_ids.button_finish()
        action = order.button_mark_done()
        self.assertEqual(action["context"]["default_check_id"], check.id)
        check.with_user(self.operator).action_pass()
        order.button_mark_done()
        self.assertEqual(order.state, "done")
        with self.assertRaisesRegex(UserError, "closed already"):
            order.action_pan_create_check()

    def test_work_order(self):
        """Its own on demand steps, and the work order waits for the check."""
        point = self._step(frequency="on_demand")
        self._step(self.paint, frequency="on_demand")
        order = self._order()
        saw, paint = order.workorder_ids
        self.assertFalse(order.pan_check_ids)
        form = self._form(saw)
        self.assertEqual((form.workorder_id, form.product_id), (saw, self.table))
        self.assertEqual(list(form.point_ids), [point])
        form.point_id = point
        check = self._create(form)
        self.assertRecordValues(
            check,
            [
                {
                    "point_id": point.id,
                    "production_id": order.id,
                    "workorder_id": saw.id,
                    "workcenter_id": self.workcenter.id,
                    "is_manual": True,
                }
            ],
        )
        self.assertEqual(len(self._form(order).point_ids), 2)
        with self.assertRaisesRegex(UserError, "checks to do"):
            saw.button_finish()
        check.with_user(self.operator).action_pass()
        saw.button_finish()
        self.assertEqual(saw.state, "done")
        with self.assertRaisesRegex(UserError, "closed already"):
            saw.action_pan_create_check()
        wizard = self.env["pan.quality.new.wizard"].with_user(self.operator)
        with self.assertRaisesRegex(UserError, "nothing to check"):
            wizard.create(
                {"workorder_id": paint.id, "point_id": point.id}
            ).action_create()

    def test_only_through_here(self):
        order = self._order()
        with self.assertRaises(AccessError):
            order.pan_check_ids.create({"title": "x", "production_id": order.id})
        wizard = self.env["pan.quality.new.wizard"].with_user(self.operator)
        with self.assertRaisesRegex(UserError, "is not on"):
            wizard.create(
                {"production_id": order.id, "title": "x", "product_id": self.wood.id}
            ).action_create()
        # The warehouse alone does not process an order.
        with self.assertRaises(AccessError):
            order.with_user(self.worker).action_pan_create_check()

    def test_template_of_a_step(self):
        """Who manages manufacturing makes the worksheets of steps, not those of the warehouse."""
        planner = self.env(user=self.planner)
        template = planner["pan.quality.template"].create(
            {"name": "Saw", "question_ids": [(0, 0, {"name": "Clean"})]}
        )
        step = self._step(test_type="worksheet", template_id=template.id)
        template.question_ids.name = "Dry"
        self.assertEqual(step.questions[0]["name"], "Dry")
        self._point(test_type="worksheet", template_id=template.id)
        with self.assertRaises(AccessError):
            template.question_ids.name = "Wet"
