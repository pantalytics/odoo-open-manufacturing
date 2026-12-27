# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.tests import tagged

from .test_quality_failure import FailureCommon


@tagged("post_install", "-at_install")
class TestFailureNext(FailureCommon):
    """What comes after: the next transfer, the backorder, the order, the batch."""

    def test_delivery_still_owes(self):
        """Eight go to the customer. The two that failed are not delivered, and are on the backorder."""
        kind = self.warehouse.out_type_id
        customer = self.env.ref("stock.stock_location_customers")
        self.env["stock.quant"]._update_available_quantity(self.product, self.stock, 11)
        self._failing(picking_type_ids=[(6, 0, kind.ids)])
        picking = self._transfer(kind, self.stock, customer, [(self.product, 10)])
        self._fail(picking.pan_check_ids, 2)
        picking.button_validate()
        self.assertEqual(picking.state, "done")
        delivered = picking.move_ids.filtered(lambda m: m.location_dest_id == customer)
        self.assertEqual(delivered.quantity, 8)
        backorder = picking.backorder_ids
        self.assertEqual(backorder.move_ids.product_uom_qty, 2)
        self.assertEqual(backorder.move_ids.location_dest_id, customer)
        self._stock(
            self.product,
            reserved=sum(backorder.move_ids.mapped("quantity")),
            Stock=1,
            Rejected=2,
        )
        self.assertEqual(backorder.move_ids.quantity, 1)
        # Now nothing of it is good.
        self._fail(backorder.pan_check_ids)
        backorder.with_context(skip_backorder=True).button_validate()
        self._stock(self.product, Rejected=3)
        self.assertEqual(backorder.backorder_ids.move_ids.product_uom_qty, 2)

    def test_next_transfer_gets_the_good_ones(self):
        """Two steps: what failed is not reserved for the next, also from a location below it."""
        self.warehouse.reception_steps = "two_steps"
        below = self._location("Below", self.warehouse.wh_input_stock_loc_id)
        self._failing(failure_location_ids=[(6, 0, below.ids)])
        entry = self.warehouse.wh_input_stock_loc_id
        picking = self._transfer(
            self.receipts, self.supplier, entry, [(self.product, 10)]
        )
        self._fail(picking.pan_check_ids, 2, location=below)
        picking.button_validate()
        self.assertEqual(picking.state, "done")
        following = picking.move_ids.move_dest_ids
        self.assertEqual(following.product_uom_qty, 8)
        self.assertEqual(following.move_line_ids.location_id, entry)
        self._stock(self.product, reserved=8, Input=8, Below=2)

    def test_pulled_transfer(self):
        """A pick for a delivery that waits for it: two are picked again."""
        shelf, out = self._location("Shelf"), self._location("Out")
        kind = self.warehouse.int_type_id
        customer = self.env.ref("stock.stock_location_customers")
        self.env["stock.quant"]._update_available_quantity(self.product, shelf, 12)
        self._failing(picking_type_ids=[(6, 0, kind.ids)])
        pick = self._transfer(kind, shelf, out, [(self.product, 10)], confirm=False)
        ship = self._transfer(
            self.warehouse.out_type_id, out, customer, [(self.product, 10)], False
        ).sudo()
        ship.move_ids.write(
            {
                "procure_method": "make_to_order",
                "move_orig_ids": [(6, 0, pick.move_ids.ids)],
            }
        )
        (pick.sudo() | ship).action_confirm()
        pick.sudo().action_assign()
        self._fail(pick.pan_check_ids, 2)
        pick.button_validate()
        self.assertEqual(ship.move_ids.quantity, 8)
        self.assertEqual(ship.move_ids.move_line_ids.location_id, out)
        backorder = pick.backorder_ids
        self.assertEqual(backorder.move_ids.product_uom_qty, 2)
        backorder.pan_check_ids.action_pass()
        backorder.button_validate()
        self.assertEqual(ship.move_ids.quantity, 10)
        ship.button_validate()
        self._stock(self.product, Rejected=2)

    def test_two_transfers_at_once(self):
        """As a batch does: each has its own failed ones."""
        self._failing()
        one, two = self._receipt(), self._receipt([(self.product, 7)])
        self._fail(one.pan_check_ids, 2)
        self._fail(two.pan_check_ids, 3, location=self.repair)
        (one | two).button_validate()
        self.assertEqual((one.state, two.state), ("done", "done"))
        self._stock(self.product, Stock=12, Rejected=2, Repair=3)

    def test_sold_and_bought(self):
        """Eight are delivered on the sales order, ten are received on the purchase order. Only with those apps."""
        partner = self.env["res.partner"].create({"name": "Partner"})
        line = {"product_id": self.product.id, "price_unit": 1}
        if "purchase_line_id" in self.env["stock.move"]._fields:
            point = self._failing()
            order = self.env["purchase.order"].create(
                {
                    "partner_id": partner.id,
                    "order_line": [(0, 0, {**line, "product_qty": 10})],
                }
            )
            order.button_confirm()
            picking = order.picking_ids
            self._fail(picking.pan_check_ids, 2)
            picking.button_validate()
            self.assertEqual(order.order_line.qty_received, 10)
            self.assertEqual(len(order.picking_ids), 1)
            self._stock(self.product, Stock=8, Rejected=2)
            point.active = False
        if "sale_line_id" in self.env["stock.move"]._fields:
            self.env["stock.quant"]._update_available_quantity(
                self.other, self.stock, 20
            )
            kind = self.warehouse.out_type_id
            self._failing(self.other, picking_type_ids=[(6, 0, kind.ids)])
            line = {"product_id": self.other.id, "price_unit": 1}
            order = self.env["sale.order"].create(
                {
                    "partner_id": partner.id,
                    "order_line": [(0, 0, {**line, "product_uom_qty": 10})],
                }
            )
            order.action_confirm()
            picking = order.picking_ids
            self._fail(picking.pan_check_ids, 2)
            picking.button_validate()
            self.assertEqual(order.order_line.qty_delivered, 8)
            backorder = order.picking_ids - picking
            backorder.pan_check_ids.action_pass()
            backorder.button_validate()
            self.assertEqual(order.order_line.qty_delivered, 10)
            self._stock(self.other, Stock=8, Rejected=2)

    def test_batch(self):
        """Only with stock_picking_batch: the run `all` of tools/ci_test.sh has it."""
        if "stock.picking.batch" not in self.env:
            return
        self._failing()
        one, two = self._receipt(), self._receipt([(self.product, 7)])
        batch = self.env["stock.picking.batch"].create(
            {
                "picking_type_id": self.receipts.id,
                "picking_ids": [(6, 0, (one | two).ids)],
            }
        )
        batch.action_confirm()
        self._fail(one.pan_check_ids, 2)
        two.pan_check_ids.action_pass()
        batch.action_done()
        self.assertEqual((one.state, two.state), ("done", "done"))
        self._stock(self.product, Stock=15, Rejected=2)
