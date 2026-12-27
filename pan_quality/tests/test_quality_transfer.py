# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.exceptions import UserError
from odoo.tests import Form, tagged

from .common import QualityCommon


@tagged("post_install", "-at_install")
class TestTransfer(QualityCommon):
    def test_validate_asks_then_books(self):
        self._point(title="First", sequence=1)
        self._point(title="Second", sequence=2)
        picking = self._receipt()
        wizard = self._wizard(picking.button_validate())
        self.assertEqual((wizard.title, wizard.position), ("First", "1 of 2"))
        wizard.action_pass()
        self.assertEqual((wizard.title, wizard.position), ("Second", "2 of 2"))
        self.assertEqual(picking.state, "assigned")
        action = wizard.action_pass()
        self.assertEqual(action["type"], "ir.actions.act_window_close")
        self.assertIs(picking.button_validate(), True)
        self.assertEqual(picking.state, "done")

    def test_failed_blocks_everywhere(self):
        self._point()
        picking = self._receipt()
        picking.pan_check_ids.action_fail()
        picking.move_ids.picked = True
        action = picking.button_validate()
        self.assertEqual(action["res_model"], "pan.quality.failed.wizard")
        self.assertEqual(picking.state, "assigned")
        for call in (
            picking._action_done,
            picking.move_ids._action_done,
            picking.with_context(
                skip_backorder=True, pan_skip=True, is_scrap=True
            )._action_done,
            picking.move_ids.sudo()._action_done,
        ):
            with self.assertRaisesRegex(UserError, "failed quality checks"):
                call()
        self.assertEqual(picking.state, "assigned")
        picking.pan_check_ids.action_check_again().action_pass()
        picking.button_validate()
        self.assertEqual(picking.state, "done")

    def _failed(self, action):
        self.assertEqual(action["res_model"], "pan.quality.failed.wizard", action)
        return (
            self.env["pan.quality.failed.wizard"]
            .with_user(self.worker)
            .browse(action["res_id"])
        )

    def test_failed_check_and_the_rest(self):
        """What failed stays; the other products and the good part come in now."""
        self.manager.name = "Mia Manager"
        member = self.quality_user
        self.env.ref("pan_quality.team_quality").user_ids = member
        self._point(product_ids=(self.product | self.serial).ids)
        lines = [(self.product, 10), (self.serial, 6), (self.other, 5)]
        picking = self._receipt(lines)
        picking.partner_id = vendor = self.env["res.partner"].create({"name": "V"})
        self.product.product_tmpl_id.invalidate_recordset()
        serial_line = picking.move_line_ids.filtered(
            lambda x: x.product_id == self.serial
        )
        serial_line.lot_name = "L1"
        picking.pan_check_ids.action_fail()
        wizard = self._failed(picking.button_validate())
        self.assertIn("Mia Manager", wizard.who)
        self.assertTrue(wizard.has_rest)
        wizard.action_create_alerts()
        wizard.action_create_alerts()
        alerts = picking.pan_alert_ids
        self.assertEqual(alerts.product_id, self.product | self.serial)
        self.assertEqual(len(alerts), 2, "one each")
        self.assertEqual(alerts.partner_id, vendor)
        self.assertEqual(alerts.team_id, self.env.ref("pan_quality.team_quality"))
        self.assertEqual(alerts.activity_ids.user_id, member)
        line = wizard.line_ids.filtered(lambda x: x.product_id == self.product)
        self.assertEqual(line.quantity, 10)
        line.good_qty = 10
        with self.assertRaisesRegex(UserError, "fewer than 10"):
            wizard.action_rest()
        line.good_qty = 8
        self.assertIs(wizard.action_rest(), True)
        self.assertEqual(picking.state, "done")
        quant = self.env["stock.quant"]._get_available_quantity
        self.assertEqual(
            [quant(p, self.stock) for p in (self.product, self.serial, self.other)],
            [8, 0, 5],
        )
        backorder = picking.backorder_ids
        self.assertEqual(
            {m.product_id: m.product_uom_qty for m in backorder.move_ids},
            {self.product: 2, self.serial: 6},
        )
        self.assertEqual(set(backorder.pan_check_ids.mapped("state")), {"none"})

    def test_no_more_than_the_good_part(self):
        self._point()
        picking = self._receipt()
        picking.pan_check_ids.action_fail()
        picking.pan_check_ids._set_good(8)
        picking.move_ids.write({"quantity": 9, "picked": True})
        with self.assertRaisesRegex(UserError, "failed quality checks"):
            picking._action_done()
        picking.move_ids.quantity = 8
        picking.with_context(skip_backorder=True).button_validate()
        self.assertEqual(picking.state, "done")

    def test_a_check_of_the_whole_transfer_has_no_rest(self):
        self._point(measure_on="operation", product_ids=False)
        picking = self._receipt()
        picking.pan_check_ids.action_fail()
        wizard = self._failed(picking.button_validate())
        self.assertFalse(wizard.has_rest)
        with self.assertRaises(UserError):
            wizard.action_rest()

    def test_changed_after_it_was_done(self):
        """Another lot on a line of a done transfer is a lot that nobody looked at."""
        self._point(measure_on="line", product_ids=self.serial.ids)
        picking = self._receipt([(self.serial, 5)])
        picking.move_line_ids.lot_name = "GOOD"
        picking._pan_sync_checks()
        picking.pan_check_ids.action_pass()
        picking.button_validate()
        self.assertEqual(picking.state, "done")
        line = picking.move_line_ids
        line.quantity = 4  # a correction of what was checked
        lot = self.env["stock.lot"].create(
            {"name": "BAD", "product_id": self.serial.id}
        )
        with self.assertRaisesRegex(UserError, "needs a quality check"):
            line.lot_id = lot

    def test_open_blocks_the_direct_call(self):
        self._point()
        picking = self._receipt()
        picking.move_ids.picked = True
        with self.assertRaisesRegex(UserError, "checks to do"):
            picking._action_done()

    def test_batch_of_transfers(self):
        self._point()
        one, two = self._receipt(), self._receipt([(self.other, 1)])
        self._wizard((one | two).button_validate())
        self.assertEqual((one.state, two.state), ("assigned", "assigned"))
        one.pan_check_ids.action_pass()
        (one | two).button_validate()
        self.assertEqual((one.state, two.state), ("done", "done"))

    def test_not_must_pass(self):
        self._point(must_pass=False)
        picking = self._receipt()
        picking.pan_check_ids.action_fail()
        picking.button_validate()
        self.assertEqual((picking.state, picking.pan_check_state), ("done", "fail"))

    def test_point_made_after_the_transfer(self):
        picking = self._receipt()
        self._point()
        self.assertFalse(picking.pan_check_ids)
        self._wizard(picking.button_validate())
        self.assertEqual(len(picking.pan_check_ids), 1)

    def test_part_picked_and_backorder(self):
        self._point(product_ids=False)
        picking = self._receipt([(self.product, 10), (self.other, 5)])
        move = picking.move_ids.filtered(lambda m: m.product_id == self.product)
        move.write({"quantity": 4, "picked": True})
        wizard = self._wizard(picking.button_validate())
        self.assertEqual(wizard.check_ids.product_id, self.product, "only what goes")
        wizard.action_pass()
        action = picking.button_validate()
        self.assertEqual(action["res_model"], "stock.backorder.confirmation")
        Form.from_action(self.env(user=self.worker), action).save().process()
        self.assertEqual(picking.state, "done")
        backorder = picking.backorder_ids
        self.assertEqual(picking.pan_check_ids.mapped("state"), ["pass"])
        self.assertEqual(len(backorder.pan_check_ids), 2, "both have to be checked")
        self.assertEqual(set(backorder.pan_check_ids.mapped("state")), {"none"})

    def test_failed_goods_go_elsewhere(self):
        location = self.env["stock.location"].create(
            {"name": "Rejected", "location_id": self.stock.id, "usage": "internal"}
        )
        self._point(
            test_type="measure",
            tolerance_min=1,
            tolerance_max=2,
            failure_location_ids=[(6, 0, location.ids)],
        )
        picking = self._receipt([(self.product, 10), (self.other, 5)])
        wizard = self._wizard(picking.button_validate())
        with self.assertRaisesRegex(UserError, "enter the measure"):
            wizard.action_pass()
        wizard.measure = 3
        wizard.action_pass()
        wizard.action_confirm_measure()
        self.assertEqual(wizard.phase, "failed")
        with self.assertRaisesRegex(UserError, "not a failure location"):
            wizard.check_id._set_failure_location(self.supplier)
        wizard.failure_location_id = location
        wizard.action_next()
        line = picking.move_line_ids.filtered(lambda x: x.product_id == self.product)
        self.assertEqual(line.location_dest_id, location)
        line.location_dest_id = self.stock  # changed back on the transfer
        picking.button_validate()
        self.assertEqual(picking.state, "done")
        quant = self.env["stock.quant"]._get_available_quantity
        self.assertEqual(quant(self.product, location), 10)
        self.assertEqual(quant(self.other, location), 0)

    def test_lot_entered_after_the_answer(self):
        """A result counts for the lot it was given for, not for the next one."""
        self._point(measure_on="line", product_ids=[(6, 0, self.serial.ids)])
        picking = self._receipt([(self.serial, 5)])
        line = picking.move_line_ids
        line.lot_name = "GOOD"
        picking._pan_sync_checks()
        picking.pan_check_ids.action_pass()
        line.lot_name = "BAD"
        wizard = self._wizard(picking.button_validate())
        self.assertEqual(wizard.lot_name, "BAD")

    def test_cancel_and_done_leave_no_open_checks(self):
        self._point()
        picking = self._receipt()
        picking.action_cancel()
        self.assertFalse(picking.pan_check_ids)

    def test_closed_transfer(self):
        point = self._point()
        picking = self._receipt()
        picking.pan_check_ids.action_pass()
        picking.button_validate()
        with self.assertRaisesRegex(UserError, "closed already"):
            picking.pan_check_ids.action_check_again()
        point.product_ids = self.other
        with self.assertRaisesRegex(UserError, "needs a quality check"):
            self.env["stock.move.line"].create(
                {
                    "picking_id": picking.id,
                    "product_id": self.other.id,
                    "quantity": 1,
                    "location_id": self.supplier.id,
                    "location_dest_id": self.stock.id,
                }
            )

    def test_scrap_is_free(self):
        self._point()
        self.env["stock.quant"]._update_available_quantity(self.product, self.stock, 5)
        picking = self._receipt()
        scrap = self.env["stock.scrap"].create(
            {
                "product_id": self.product.id,
                "scrap_qty": 1,
                "picking_id": picking.id,
                "location_id": self.stock.id,
            }
        )
        scrap.action_validate()
        self.assertEqual(scrap.state, "done")

    def test_wizard_check_again_and_alert(self):
        self._point()
        picking = self._receipt()
        wizard = self._wizard(picking.button_validate())
        wizard.action_fail()
        self.assertEqual(wizard.phase, "failed")
        first = wizard.check_id
        wizard.action_create_alert()
        self.assertEqual((wizard.phase, wizard.alert_ids), ("failed", first.alert_ids))
        self.assertEqual(first.alert_ids.product_id, self.product)
        self.assertEqual(self._failed(wizard.action_next()).line_ids.check_id, first)
        wizard.action_check_again()
        self.assertEqual((wizard.phase, wizard.position), ("ask", "1 of 1"))
        self.assertNotEqual(wizard.check_id, first)
        wizard.action_pass()
        picking.button_validate()
        self.assertEqual(picking.state, "done")
