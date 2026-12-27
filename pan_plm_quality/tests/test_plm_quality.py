# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.addons.pan_plm.tests.common import PlmCommon
from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged


@tagged("post_install", "-at_install")
class TestPlmQuality(PlmCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.cut = cls.bom.operation_ids[0]
        cls.read, cls.length = cls.env["pan.quality.point"].create(
            [
                {
                    "title": "Read",
                    "operation_id": cls.cut.id,
                    "test_type": "instructions",
                    "note": "<p>Goggles on</p>",
                },
                {
                    "title": "Length",
                    "operation_id": cls.cut.id,
                    "test_type": "measure",
                    "tolerance_min": 9,
                    "tolerance_max": 11,
                },
            ]
        )

    def _steps(self, change):
        points = change.new_bom_id.operation_ids.pan_point_ids
        return points.with_user(self.engineer)

    def test_steps_in_what_changed(self):
        change = self._change()
        self.assertFalse(change.line_ids)
        steps = self._steps(change)
        self.assertEqual(steps.mapped("title"), ["Read", "Length"])
        read, length = steps
        read.note = "<p>Goggles and gloves on</p>"
        length.tolerance_max = 10.5
        self.env["pan.quality.point"].with_user(self.engineer).create(
            {
                "title": "Photo",
                "operation_id": change.new_bom_id.operation_ids[1].id,
                "test_type": "picture",
            }
        )
        self.assertEqual(
            {(x.action, x.name, x.old_value, x.new_value) for x in change.line_ids},
            {
                ("update", "Read", "Goggles on", "Goggles and gloves on"),
                ("update", "Length", "11", "10.5"),
                ("add", "Photo", "", ""),
            },
        )
        self.assertEqual(self.length.tolerance_max, 11, "the current one is as it was")

    def test_approval_is_for_the_steps_too(self):
        self._role(self.review, self.approver)
        change = self._change()
        change.stage_id = self.review
        self._answer(change, self.approver)
        self.assertEqual(change.approval_ids.state, "approved")
        self._steps(change)[1].tolerance_max = 99
        self.assertEqual(change.approval_ids.state, "outdated")

    def test_approval_is_for_what_a_step_is_about(self):
        """A step that is for other products only, or asked per piece, is not the step that was approved."""
        self._role(self.review, self.approver)
        change = self._change()
        change.stage_id = self.review
        category = self.env["product.category"].create({"name": "Other"})
        for vals in (
            {"product_ids": self.table.ids},
            {"product_category_ids": category.ids},
            {"measure_on": "operation"},
        ):
            self._answer(change, self.approver)
            self.assertEqual(change.approval_ids.state, "approved")
            self._steps(change)[1].write(vals)
            self.assertEqual(change.approval_ids.state, "outdated", vals)

    def test_current_steps_changed(self):
        change = self._change()
        self.length.tolerance_max = 12
        self.assertEqual(change.conflict_line_ids.mapped("new_value"), ["12"])
        action = change.action_up_to_date()
        wizard = self.env["pan.plm.update.wizard"].browse(action["res_id"])
        wizard.action_mine()
        self.assertFalse(change.has_conflict)
        self.assertEqual(
            change.line_ids.mapped(lambda x: (x.old_value, x.new_value)), [("12", "11")]
        )

    def test_new_orders_get_the_new_steps(self):
        change = self._change()
        self._steps(change)[1].tolerance_max = 10.5
        change.stage_id = self.ready
        change.action_apply()
        order = self.env["mrp.production"].create({"product_id": self.table.id})
        order.action_confirm()
        self.assertEqual(order.pan_check_ids.mapped("title"), ["Read", "Length"])
        self.assertEqual(order.pan_check_ids[1].tolerance_max, 10.5)

    def test_engineer_writes_only_the_new_steps(self):
        change = self._change()
        with self.assertRaises(AccessError):
            self.length.with_user(self.engineer).tolerance_max = 99
        with self.assertRaises(AccessError):
            self._steps(change)[1].operation_id = self.cut

    def test_a_step_of_a_colleague(self):
        change = self._change()
        self.length.tolerance_max = 12
        self.env["pan.quality.point"].create(
            {
                "title": "Photo",
                "operation_id": self.cut.id,
                "test_type": "picture",
            }
        )
        action = change.action_up_to_date()
        wizard = self.env["pan.plm.update.wizard"].with_user(self.engineer)
        wizard = wizard.browse(action["res_id"])
        self.assertEqual(set(wizard.line_ids.mapped("name")), {"Length", "Photo"})
        wizard.action_theirs()
        self.assertFalse(change.has_conflict)
        self.assertFalse(change.line_ids, "the same as the current version")
        steps = self._steps(change)
        self.assertEqual(steps.mapped("title"), ["Read", "Length", "Photo"])
        self.assertEqual(steps.operation_id.bom_id, change.new_bom_id)

    def _orders_and_a_new_version(self, count):
        orders = self.env["mrp.production"]
        for _number in range(count):
            orders |= orders.create({"product_id": self.table.id, "product_qty": 2})
        orders.action_confirm()
        change = self._change()
        steps = self._steps(change)
        steps[0].active = False
        steps[1].tolerance_max = 10.5
        change.stage_id = self.ready
        change.action_apply()
        return orders, change

    def test_an_order_to_the_new_version(self):
        order, change = self._orders_and_a_new_version(1)
        self.assertEqual(order.pan_check_ids.mapped("title"), ["Read", "Length"])
        order.action_pan_new_version()
        self.assertEqual(order.bom_id, change.new_bom_id)
        self.assertEqual(order.pan_check_ids.mapped("title"), ["Length"])
        self.assertEqual(order.pan_check_ids.tolerance_max, 10.5)
        self.assertEqual(order.pan_check_ids.workorder_id, order.workorder_ids[0])

    def test_an_order_with_an_answer_stays(self):
        order, _change = self._orders_and_a_new_version(1)
        order.pan_check_ids[0].action_pass()
        self.assertFalse(order.pan_new_bom_id)
        with self.assertRaises(UserError):
            order.action_pan_new_version()
        self.assertEqual(order.bom_id, self.bom)

    def test_back_to_the_old_steps(self):
        _order, _change = self._orders_and_a_new_version(1)
        action = self.bom.with_user(self.engineer).action_pan_restore()
        change = self.env["pan.plm.change"].browse(action["res_id"])
        self.assertEqual(
            self._rows(change.line_ids),
            {
                ("step", "add", "Read", ""),
                ("step", "update", "Length", "tolerance_max"),
            },
        )
