# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.exceptions import AccessError, UserError
from odoo.tests import Form, tagged

from .common import QualityMrpCommon


@tagged("post_install", "-at_install")
class TestQualityMrp(QualityMrpCommon):
    def test_order_waits_for_its_checks(self):
        self._point(product_ids=self.table.ids, picking_type_ids=self.make.ids)
        order = self._order()
        self.assertEqual(len(order.pan_check_ids), 1)
        self.assertFalse(order.pan_check_ids.workorder_id)
        wizard = self._wizard(order.button_mark_done(), self.operator)
        self.assertNotEqual(order.state, "done")
        wizard.action_fail()
        action = order.button_mark_done()
        self.assertEqual(action["res_model"], "pan.quality.failed.wizard")
        self.assertNotEqual(order.state, "done")
        order.pan_check_ids.action_check_again().action_pass()
        order.button_mark_done()
        self.assertEqual(order.state, "done")

    def test_other_ways_to_done(self):
        self._point(product_ids=self.table.ids, picking_type_ids=self.make.ids)
        order = self._order()
        order.qty_producing = 5
        order.move_raw_ids.picked = True
        with self.assertRaisesRegex(UserError, "checks to do"):
            order.write({"state": "done"})
        with self.assertRaisesRegex(UserError, "checks to do"):
            order._post_inventory()
        with self.assertRaisesRegex(UserError, "checks to do"):
            order.with_context(skip_mo_check=True, skip_backorder=True).write(
                {"state": "done"}
            )

    def test_work_order_waits_for_its_steps(self):
        self._step(
            title="Length", test_type="measure", tolerance_min=1, tolerance_max=2
        )
        order = self._order()
        saw, paint = order.workorder_ids
        self.assertEqual(saw.pan_check_ids.title, "Length")
        self.assertFalse(paint.pan_check_ids)
        for call in (
            saw.button_finish,
            saw.action_mark_as_done,
            lambda: saw.set_state("done"),
            lambda: saw.write({"state": "done"}),
        ):
            with self.assertRaisesRegex(UserError, "checks to do"):
                call()
        self.assertNotEqual(saw.state, "done")
        paint.button_finish()
        self.assertEqual(paint.state, "done", "another work order is free")
        saw.pan_check_ids._answer(measure=1.5)
        saw.button_finish()
        self.assertEqual(saw.state, "done")

    def test_step_of_a_removed_work_order_still_counts(self):
        self._step()
        order = self._order(user=self.planner)
        check = order.pan_check_ids
        check.action_fail()
        order.workorder_ids[0].unlink()
        self.assertTrue(check.exists())
        action = order.button_mark_done()
        self.assertEqual(action["res_model"], "pan.quality.failed.wizard")
        self.assertNotEqual(order.state, "done")

    def test_no_way_around_an_open_step(self):
        self._step()
        for get_rid in ("action_cancel", "unlink"):
            order = self._order(user=self.planner)
            getattr(order.workorder_ids[0], get_rid)()
            self.assertTrue(order.button_mark_done()["context"]["default_check_id"])
            self.assertNotEqual(order.state, "done", get_rid)
            order.pan_check_ids.action_pass()
            order.button_mark_done()
            self.assertEqual(order.state, "done", get_rid)

    def test_backorder_gets_its_own(self):
        self._step()
        self._point(product_ids=self.table.ids, picking_type_ids=self.make.ids)
        order = self._order(quantity=5)
        order.qty_producing = 2
        order._set_qty_producing()
        self.assertEqual(len(order.pan_check_ids), 2)
        order.pan_check_ids.action_pass()
        action = order.button_mark_done()
        self.assertEqual(action["res_model"], "mrp.production.backorder")
        Form.from_action(self.env(user=self.operator), action).save().action_backorder()
        self.assertEqual(order.state, "done")
        backorder = order.production_group_id.production_ids - order
        self.assertEqual(backorder.product_qty, 3)
        self.assertEqual(backorder.pan_check_ids.mapped("state"), ["none", "none"])
        self.assertEqual(
            backorder.pan_check_ids.workorder_id, backorder.workorder_ids[0]
        )

    def test_lot_made_at_the_end(self):
        """Odoo makes the lot in the same step as closing; the check on it still comes first, and is kept."""
        self._bom(self.serial)
        self._point(
            product_ids=self.serial.ids,
            picking_type_ids=self.make.ids,
            measure_on="line",
        )
        order = self._order(self.serial)
        self.assertFalse(order.pan_check_ids)
        wizard = self._wizard(order.button_mark_done(), self.operator)
        self.assertEqual(wizard.lot_name, order.lot_producing_ids.name)
        wizard.action_pass()
        order.button_mark_done()
        self.assertEqual(order.state, "done")

    def test_failed_goes_elsewhere(self):
        location = self.env["stock.location"].create(
            {"name": "Rejected", "location_id": self.stock.id, "usage": "internal"}
        )
        self._point(
            product_ids=self.table.ids,
            picking_type_ids=self.make.ids,
            failure_location_ids=location.ids,
        )
        order = self._order()
        order.pan_check_ids.action_fail()
        order.pan_check_ids._set_failure_location(location)
        order.button_mark_done()
        self.assertEqual(order.state, "done")
        quant = self.env["stock.quant"]._get_available_quantity
        self.assertEqual(quant(self.table, location, strict=True), 5)
        self.assertEqual(quant(self.table, self.stock, strict=True), 0)

    def test_copy_of_the_bom_has_its_own_steps(self):
        step = self._step()
        copy = self.bom.with_user(self.planner).copy()
        steps = copy.operation_ids[0].pan_point_ids
        self.assertEqual(steps.title, "Look")
        self.assertNotEqual(steps, step)
        self.assertNotEqual(steps.name, step.name)
        steps.sudo().title = "Other"
        self.assertEqual(step.title, "Look")

    def test_who_changes_steps(self):
        step = self._step()
        point = self._point()
        step.with_user(self.planner).title = "Better"
        with self.assertRaises(AccessError):
            point.with_user(self.planner).title = "Better"
        with self.assertRaises(AccessError):
            step.with_user(self.operator).title = "Better"
        point.with_user(self.manager).title = "Better"

    def test_deleted_operation(self):
        used, new = self._step(), self._step(self.paint)
        order = self._order()
        order.workorder_ids[1].pan_check_ids.sudo().unlink()
        self.saw.unlink()
        self.paint.unlink()
        self.assertFalse(new.exists())
        self.assertFalse(used.active)
        self.assertTrue(order.pan_check_ids)

    def test_cancel(self):
        self._step()
        order = self._order()
        order.action_cancel()
        self.assertEqual(order.state, "cancel")
        self.assertFalse(order.pan_check_ids)

    def test_alert_from_a_work_order(self):
        self._step()
        order = self._order()
        action = order.pan_check_ids.action_create_alert()
        alert = (
            self.env["pan.quality.alert"]
            .with_user(self.operator)
            .with_context(**action["context"])
            .create({"title": "Crooked"})
        )
        self.assertEqual(alert.workcenter_id, self.workcenter)
        self.assertEqual(order.pan_alert_ids, alert)

    def test_label_of_what_is_made(self):
        """Before the order is done: Odoo's own label of a finished product is there only after."""
        self._point(
            test_type="print_label",
            test_report_type="zpl",
            product_ids=False,
            picking_type_ids=self.make.ids,
        )
        order = self._order(quantity=4)
        check = order.pan_check_ids
        text = self._printed(check.action_print_label(), self.operator)
        self.assertEqual((text.count("^XA"), "Table" in text), (4, True))
        order.qty_producing = 3
        text = self._printed(check.action_print_label(), self.operator)
        self.assertEqual(text.count("^XA"), 3)
        for tracking, lots, labels in (("lot", ["L1"], 1), ("serial", ["S1", "S2"], 2)):
            product = self.env["product.product"].create(
                {"name": tracking, "is_storable": True, "tracking": tracking}
            )
            self._bom(product)
            order = self._order(product, 2)
            check = order.pan_check_ids
            with self.assertRaisesRegex(UserError, "enter the lot"):
                check.action_print_label()
            order.lot_producing_ids = self.env["stock.lot"].create(
                [{"name": name, "product_id": product.id} for name in lots]
            )
            text = self._printed(check.action_print_label(), self.operator)
            self.assertEqual(text.count("^XA"), labels)
            for name in lots:
                self.assertIn(name, text)
