# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.exceptions import UserError
from odoo.tests import tagged

from .test_failure_routes import RoutesCommon


@tagged("post_install", "-at_install")
class TestFailureReturn(RoutesCommon):
    """What comes back of a transfer of which a part failed."""

    def _return(self, picking, method="action_create_returns_all"):
        wizard = (
            self.env["stock.return.picking"]
            .with_context(active_id=picking.id, active_model="stock.picking")
            .create({"picking_id": picking.id})
        )
        if method != "action_create_returns_all":
            for line in wizard.product_return_moves:
                line.quantity = line.move_id.quantity
        back = getattr(wizard, method)()["res_id"]
        return self.env["stock.picking"].browse(back).with_user(self.worker)

    def test_return_all_of_a_delivery(self):
        """Only what was delivered comes back: what failed never left, and stays where it is."""
        self._check(self.warehouse.out_type_id)
        for method in (
            "action_create_returns_all",
            "action_create_returns",
            "action_create_exchanges",
        ):
            before = self._count(self.product).get((self.rejected.id,), (0, 0))[0]
            delivery = self._deliver("ship_only")
            self._fail(delivery.pan_check_ids, 4)
            self._done(delivery)
            back = self._return(delivery, method)
            self.assertEqual(back.move_ids.location_id, self.customer)
            self.assertEqual(sum(back.move_ids.mapped("quantity")), 6, method)
            self._done(back)
            after = self._count(self.product)[(self.rejected.id,)][0]
            self.assertEqual(after - before, 4, method)
            new = self.env["stock.picking"].search([("id", ">", back.id)])
            if method == "action_create_exchanges":
                self.assertEqual(sum(new.move_ids.mapped("product_qty")), 6)
            else:
                self.assertFalse(new)

    def test_return_all_of_what_all_failed(self):
        self._check(self.warehouse.out_type_id)
        delivery = self._deliver("ship_only")
        self._fail(delivery.pan_check_ids)
        self._done(delivery)
        with self.assertRaisesRegex(UserError, "nothing to return"):
            self._return(delivery)

    def test_return_all_of_a_receipt(self):
        """All of it came in, so all of it can go back to the vendor, also what failed."""
        self._failing()
        receipt = self._receipt()
        self._fail(receipt.pan_check_ids, 4)
        self._done(receipt)
        self._stock(self.product, Stock=106, Rejected=4)
        back = self._return(receipt)
        self._done(back)
        self.assertEqual(back.move_ids.location_dest_id, self.supplier)
        self._stock(self.product, Stock=100)

    def test_return_all_of_what_was_sold(self):
        """Only with Sales. Nothing is delivered in the end, and never less than that."""
        if "sale_line_id" not in self.env["stock.move"]._fields:
            return
        self._check(self.warehouse.out_type_id)
        partner = self.env["res.partner"].create({"name": "Partner"})
        self.product.invoice_policy = "delivery"
        line = {"product_id": self.product.id, "product_uom_qty": 10}
        order = self.env["sale.order"].create(
            {"partner_id": partner.id, "order_line": [(0, 0, line)]}
        )
        order.action_confirm()
        delivery = order.picking_ids.with_user(self.worker)
        self._fail(delivery.pan_check_ids, 4)
        self._done(delivery)
        self.assertEqual(order.order_line.qty_delivered, 6)
        self._done(self._return(delivery))
        self.assertEqual(order.order_line.qty_delivered, 0)
        self.assertEqual(order.order_line.qty_to_invoice, 0)
