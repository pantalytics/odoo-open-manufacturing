# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import QualityMrpCommon


@tagged("post_install", "-at_install")
class TestSubcontracting(QualityMrpCommon):
    """Only with mrp_subcontracting, which this module does not need: the run `all` of tools/ci_test.sh has it."""

    def test_checks_of_the_subcontracted_order(self):
        if "subcontractor_ids" not in self.env["mrp.bom"]._fields:
            return
        vendor = self.env["res.partner"].create({"name": "Vendor"})
        chair = self.env["product.product"].create(
            {"name": "Chair", "is_storable": True}
        )
        self.env["mrp.bom"].create(
            {
                "product_tmpl_id": chair.product_tmpl_id.id,
                "type": "subcontract",
                "subcontractor_ids": vendor.ids,
                "bom_line_ids": [(0, 0, {"product_id": self.product.id})],
            }
        )
        # Odoo makes this type archived; who wants checks there shows it first.
        self.warehouse.subcontracting_type_id.active = True
        self._point(
            product_ids=chair.ids,
            picking_type_ids=self.warehouse.subcontracting_type_id.ids,
        )
        picking = self._receipt([(chair, 3)], confirm=False).sudo()
        picking.partner_id = vendor
        picking.action_confirm()
        order = picking.move_ids.move_orig_ids.production_id
        self.assertEqual(len(order.pan_check_ids), 1)
        action = picking.with_user(self.worker).button_validate()
        wizard = self._wizard(action)
        self.assertEqual(picking.state, "assigned")
        picking.move_ids.picked = True
        with self.assertRaisesRegex(UserError, "checks to do"):
            picking._action_done()
        wizard.action_pass()
        picking.with_user(self.worker).button_validate()
        self.assertEqual((picking.state, order.state), ("done", "done"))
