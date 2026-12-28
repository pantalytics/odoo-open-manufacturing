# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.tests import tagged

from .test_quality_failure import FailureCommon


class RoutesCommon(FailureCommon):
    """With the routes Odoo makes for a warehouse, where the next transfer is made when this one is done."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.customer = cls.env.ref("stock.stock_location_customers")
        cls.dozen = cls.env.ref("uom.product_uom_dozen")
        cls.env["stock.quant"]._update_available_quantity(cls.product, cls.stock, 100)

    def _deliver(self, steps, quantity=10, unit=None, dest=None, product=None):
        """The first transfer for what a customer wants."""
        self.warehouse.delivery_steps = steps
        product = product or self.product
        rule = self.env["stock.rule"]
        before = self.env["stock.picking"].search([], order="id desc", limit=1).id or 0
        rule.run(
            [
                rule.Procurement(
                    product,
                    quantity,
                    unit or product.uom_id,
                    dest or self.customer,
                    "Order",
                    "Order",
                    self.company,
                    {"warehouse_id": self.warehouse},
                )
            ]
        )
        picking = self.env["stock.picking"].search([("id", ">", before)])
        self.assertEqual(len(picking), 1)
        picking.action_assign()
        return picking.with_user(self.worker)

    def _check(self, kind, *products, **vals):
        return self._failing(*products, picking_type_ids=[(6, 0, kind.ids)], **vals)

    def _done(self, picking):
        picking.pan_check_ids.filtered(lambda c: c.state == "none").action_pass()
        picking.with_context(skip_backorder=True).button_validate()
        self.assertEqual(picking.state, "done")

    def _delivered(self, product=None):
        moves = self.env["stock.move"].search(
            [
                ("product_id", "=", (product or self.product).id),
                ("location_dest_id", "=", self.customer.id),
                ("state", "=", "done"),
            ]
        )
        return sum(moves.mapped("product_qty"))

    def _finish(self, picking):
        """Everything that is still open after this one, until nothing is."""
        for _step in range(10):
            todo = self.env["stock.picking"].search(
                [("id", ">", picking.id), ("state", "=", "assigned")]
            )
            if not todo:
                return
            for one in todo:
                self._done(one.with_user(self.worker))


@tagged("post_install", "-at_install")
class TestFailureRoutes(RoutesCommon):
    def test_failed_at_the_pick(self):
        for steps in ("pick_ship", "pick_pack_ship"):
            self.warehouse.delivery_steps = steps
            point = self._check(self.warehouse.pick_type_id)
            before = self._delivered()
            pick = self._deliver(steps)
            self.assertFalse(pick.move_ids.move_dest_ids)
            self._fail(pick.pan_check_ids, 2)
            self._done(pick)
            backorder = pick.backorder_ids
            self.assertEqual(backorder.move_ids.product_uom_qty, 2, steps)
            self.assertEqual(backorder.move_ids.location_final_id, self.customer)
            self.assertEqual(backorder.state, "assigned")
            self._finish(pick)
            self.assertEqual(self._delivered() - before, 10, steps)
            point.active = False
        self._stock(self.product, Stock=76, Rejected=4)

    def test_all_failed_at_the_pick(self):
        self.warehouse.delivery_steps = "pick_ship"
        self._check(self.warehouse.pick_type_id)
        pick = self._deliver("pick_ship")
        self._fail(pick.pan_check_ids)
        self._done(pick)
        self.assertEqual(pick.backorder_ids.move_ids.product_uom_qty, 10)
        self._finish(pick)
        self.assertEqual(self._delivered(), 10)
        self._stock(self.product, Stock=80, Rejected=10)

    def test_failed_at_the_pack(self):
        self.warehouse.delivery_steps = "pick_pack_ship"
        self._check(self.warehouse.pack_type_id)
        pick = self._deliver("pick_pack_ship")
        self._done(pick)
        pack = pick.move_ids.move_dest_ids.picking_id
        self._fail(pack.pan_check_ids, 2)
        self._done(pack)
        ship = pack.move_ids.move_dest_ids.picking_id
        self.assertEqual(ship.move_ids.product_uom_qty, 8)
        rest = pack.backorder_ids.move_ids
        self.assertEqual((rest.product_uom_qty, rest.quantity), (2, 0))
        self.assertEqual(rest.location_final_id, self.customer)

    def test_failed_at_the_delivery_after_a_pick(self):
        self._check(self.warehouse.out_type_id)
        pick = self._deliver("pick_ship")
        self._done(pick)
        ship = pick.move_ids.move_dest_ids.picking_id
        self._fail(ship.pan_check_ids, 2)
        self._done(ship)
        self.assertEqual(self._delivered(), 8)
        self.assertEqual(ship.backorder_ids.move_ids.product_uom_qty, 2)

    def test_dozens(self):
        """Two pieces of a dozen: two are owed, not the 2.04 of a dozen that is rounded."""
        for steps, kind in (
            ("ship_only", self.warehouse.out_type_id),
            ("pick_ship", self.warehouse.pick_type_id),
        ):
            self.warehouse.delivery_steps = steps
            point = self._check(kind)
            before = self._delivered()
            picking = self._deliver(steps, 1, self.dozen)
            self.assertEqual(picking.move_ids.product_uom, self.dozen)
            self._fail(picking.pan_check_ids, 2)
            self._done(picking)
            rest = picking.backorder_ids.move_ids
            self.assertEqual(rest.product_qty, 2, steps)
            self._finish(picking)
            self.assertEqual(self._delivered() - before, 12, steps)
            point.active = False
        self._stock(self.product, Stock=72, Rejected=4)

    def test_received_dozens(self):
        """All of it came in, in one step and in two: what is planned and what is done stay the same."""
        entry = self.warehouse.wh_input_stock_loc_id
        self._failing()
        for steps, dest in (("one_step", self.stock), ("two_steps", entry)):
            self.warehouse.reception_steps = steps
            picking = self._receipt([(self.other, 1)], confirm=False)
            picking.move_ids.write(
                {
                    "product_id": self.product.id,
                    "product_uom": self.dozen.id,
                    "product_uom_qty": 1,
                    "location_dest_id": dest.id,
                }
            )
            picking.sudo().action_confirm()
            self._fail(picking.pan_check_ids, 5)
            self._done(picking)
            self.assertFalse(picking.backorder_ids)
            self.assertEqual(sum(picking.move_ids.mapped("product_qty")), 12)
            good = picking.move_ids.filtered(lambda m: m.location_dest_id == dest)
            self.assertEqual((good.product_uom_qty, good.quantity), (7, 7))
        self.assertEqual(good.move_dest_ids.product_qty, 7)
        self._stock(self.product, reserved=7, Stock=107, Input=7, Rejected=10)

    def test_received_in_three_steps(self):
        """What failed is there, at every step: nobody waits for it."""
        self.warehouse.reception_steps = "three_steps"
        kinds = self.warehouse.qc_type_id | self.warehouse.store_type_id
        self._failing(picking_type_ids=[(6, 0, (self.receipts | kinds).ids)])
        entry = self.warehouse.wh_input_stock_loc_id
        step = self._transfer(
            self.receipts, self.supplier, entry, [(self.product, 10)], confirm=False
        )
        step.move_ids.sudo().location_final_id = self.stock
        step.sudo().action_confirm()
        for left in (8, 6):
            self._fail(step.pan_check_ids, 2)
            self._done(step)
            self.assertFalse(step.backorder_ids)
            following = step.move_ids.move_dest_ids
            self.assertEqual(following.product_uom_qty, left)
            step = following.picking_id.with_user(self.worker)
        self._fail(step.pan_check_ids)
        self._done(step)
        self.assertFalse(step.backorder_ids)
        self._stock(self.product, Stock=100, Rejected=10)

    def test_to_another_warehouse(self):
        """It waits in a transit location for the other warehouse, which asked for ten."""
        kind = self.warehouse.int_type_id
        transit = self.company.internal_transit_location_id
        transit.active = True
        self._check(kind)
        picking = self._transfer(kind, self.stock, transit, [(self.product, 10)])
        self._fail(picking.pan_check_ids, 2)
        self._done(picking)
        self.assertEqual(picking.backorder_ids.move_ids.product_uom_qty, 2)
        # What arrives out of it is there: nothing more comes.
        arrival = self._transfer(kind, transit, self.stock, [(self.product, 8)])
        self._fail(arrival.pan_check_ids, 3)
        self._done(arrival)
        self.assertFalse(arrival.backorder_ids)

    def test_returned(self):
        """A customer sends ten back, two are broken: all are back, and none are sent again."""
        delivery = self._deliver("ship_only")
        self._done(delivery)
        kind = self.warehouse.out_type_id.return_picking_type_id or self.receipts
        self._check(kind)
        wizard = (
            self.env["stock.return.picking"]
            .with_context(active_id=delivery.id, active_model="stock.picking")
            .create({"picking_id": delivery.id})
        )
        wizard.product_return_moves.quantity = 10
        back = self.env["stock.picking"].browse(
            wizard.action_create_returns()["res_id"]
        )
        back = back.with_user(self.worker)
        self._fail(back.pan_check_ids, 2)
        self._done(back)
        self.assertFalse(back.backorder_ids)
        self._stock(self.product, Stock=98, Rejected=2)

    def test_by_hand_at_the_pick(self):
        """In two steps: what failed at the pick is never at the delivery without a new check."""
        self.warehouse.delivery_steps = "pick_ship"
        pick = self._deliver("pick_ship")
        check = pick._pan_make_check({"title": "Look"}, self.product)
        check.action_fail()
        action = pick.button_validate()
        wizard = self.env[action["res_model"]].browse(action["res_id"])
        wizard = wizard.with_user(self.worker)
        wizard.line_ids.good_qty = 4
        wizard.action_rest()
        ship = pick.move_ids.move_dest_ids.picking_id
        self.assertEqual(ship.move_ids.product_uom_qty, 4)
        self._done(ship.with_user(self.worker))
        self.assertEqual(self._delivered(), 4)
        backorder = pick.backorder_ids
        self.assertEqual(backorder.pan_check_ids.origin_id, check)
        self.assertIsInstance(backorder.button_validate(), dict)
        self.assertNotEqual(backorder.state, "done")
        self._finish(ship)
        self.assertEqual(self._delivered(), 10)

    def test_sold(self):
        """Only with Sales. The order knows what is still to deliver, and asks for nothing twice."""
        if "sale_line_id" not in self.env["stock.move"]._fields:
            return
        self.warehouse.delivery_steps = "pick_ship"
        self._check(self.warehouse.pick_type_id)
        order = self.env["sale.order"].create(
            {
                "partner_id": self.env["res.partner"].create({"name": "Partner"}).id,
                "order_line": [
                    (0, 0, {"product_id": self.product.id, "product_uom_qty": 10})
                ],
            }
        )
        order.action_confirm()
        pick = order.picking_ids.with_user(self.worker)
        self._fail(pick.pan_check_ids, 2)
        self._done(pick)
        self.assertEqual(order.order_line.qty_delivered, 0)
        order.order_line.product_uom_qty = 11
        self._finish(pick)
        self.assertEqual(order.order_line.qty_delivered, 11)
        self._stock(self.product, Stock=87, Rejected=2)

    def test_bought(self):
        """Only with Purchase. In two steps, five fail at the second: the whole dozen was received."""
        if "purchase_line_id" not in self.env["stock.move"]._fields:
            return
        self.warehouse.reception_steps = "two_steps"
        self._check(self.warehouse.store_type_id)
        line = {
            "product_id": self.product.id,
            "product_qty": 1,
            "product_uom_id": self.dozen.id,
            "price_unit": 24,
        }
        order = self.env["purchase.order"].create(
            {
                "partner_id": self.env["res.partner"].create({"name": "Vendor"}).id,
                "order_line": [(0, 0, line)],
            }
        )
        order.button_confirm()
        receipt = order.picking_ids.with_user(self.worker)
        self._done(receipt)
        store = receipt.move_ids.move_dest_ids.picking_id
        self._fail(store.pan_check_ids, 5)
        self._done(store)
        self.assertEqual(order.order_line.qty_received, 1)
        self.assertFalse(store.backorder_ids)
        self._stock(self.product, Stock=107, Rejected=5)
        if "value" in self.env["stock.move"]._fields:
            self.assertEqual(receipt.sudo().move_ids.value, 24)

    def test_sent_back_to_the_vendor(self):
        """Only with Purchase. Six go back, two of those turn out to be good: four are off the order."""
        if "purchase_line_id" not in self.env["stock.move"]._fields:
            return
        point = self._failing()
        order = self.env["purchase.order"].create(
            {
                "partner_id": self.env["res.partner"].create({"name": "Vendor"}).id,
                "order_line": [
                    (
                        0,
                        0,
                        {
                            "product_id": self.product.id,
                            "product_qty": 1,
                            "product_uom_id": self.dozen.id,
                            "price_unit": 24,
                        },
                    )
                ],
            }
        )
        order.button_confirm()
        receipt = order.picking_ids.with_user(self.worker)
        self._fail(receipt.pan_check_ids, 5)
        self._done(receipt)
        self.assertEqual(order.order_line.qty_received, 1)
        moves = receipt.sudo().move_ids.sorted("quantity")
        self.assertEqual(moves.mapped("quantity"), [5, 7])
        if "value" in moves._fields:
            self.assertEqual(moves.mapped("value"), [10, 14])
        point.active = False
        wizard = (
            self.env["stock.return.picking"]
            .with_context(active_id=receipt.id, active_model="stock.picking")
            .create({"picking_id": receipt.id})
        )
        for line in wizard.product_return_moves:
            line.quantity = 6 if line.move_id == moves[1] else 0
        back = self.env["stock.picking"].browse(
            wizard.action_create_returns()["res_id"]
        )
        self._check(back.picking_type_id)
        back._pan_sync_checks()
        back = back.with_user(self.worker)
        self._fail(back.pan_check_ids, 2, location=self.repair)
        self._done(back)
        self.assertAlmostEqual(order.order_line.qty_received * 12, 8, 0)
        self.assertEqual(back.backorder_ids.move_ids.product_uom_qty, 2)


@tagged("post_install", "-at_install")
class TestFailurePerLine(FailureCommon):
    """Control per Lot or Line of a product without lots: the part that failed belongs to the line it comes from."""

    def test_nothing_is_asked_twice(self):
        self._failing(measure_on="line")
        picking = self._receipt()
        wizard = self._wizard(picking.button_validate())
        wizard.action_fail()
        wizard.write({"failure_location_id": self.rejected.id, "failed_qty": 2})
        wizard.action_next()
        picking._pan_sync_checks()
        self.assertEqual(len(picking.pan_check_ids), 1)
        picking.button_validate()
        self.assertEqual(picking.state, "done")
        self.assertEqual(len(picking.pan_check_ids), 1)
        self._stock(self.product, Stock=8, Rejected=2)

    def test_two_control_points(self):
        """The second is about all ten too, also when it is answered after the first took two away."""
        self._failing(title="Colour", measure_on="line")
        self._failing(title="Size", measure_on="line")
        picking = self._receipt()
        colour, size = picking.pan_check_ids.sorted("title")
        self._fail(colour, 2)
        picking._pan_sync_checks()
        self.assertEqual(picking.pan_check_ids, colour | size)
        self._fail(size, 3, location=self.repair)
        picking.button_validate()
        self.assertEqual(picking.state, "done")
        self.assertEqual(picking.pan_check_ids, colour | size)
        self._stock(self.product, Stock=5, Rejected=2, Repair=3)

    def test_checked_again(self):
        """All ten are checked again, also the two that were taken off."""
        self._failing(measure_on="line")
        picking = self._receipt()
        self._fail(picking.pan_check_ids, 2)
        again = picking.pan_check_ids.action_check_again()
        picking._pan_sync_checks()
        self.assertEqual(len(picking.pan_check_ids), 2)
        self.assertEqual(sum(again._failed_from().values()), 10)
        self._fail(again, 9)
        picking.button_validate()
        self._stock(self.product, Stock=1, Rejected=9)

    def test_only_the_failed_ones_are_picked(self):
        self._failing(measure_on="line")
        picking = self._receipt()
        line = picking.move_line_ids
        self._fail(picking.pan_check_ids, 2)
        (picking.move_line_ids - line).picked = True
        line.picked = False
        picking.with_context(skip_backorder=True).button_validate()
        self._stock(self.product, Rejected=2)
        self.assertEqual(picking.backorder_ids.move_ids.product_uom_qty, 8)

    def test_two_lines(self):
        """Each line has its own check, and its own part that failed."""
        self._failing(measure_on="line")
        picking = self._receipt()
        line = picking.move_line_ids
        line.quantity = 6
        line.copy({"move_id": line.move_id.id, "quantity": 4})
        picking._pan_sync_checks()
        self.assertEqual(len(picking.pan_check_ids), 2)
        for check, failed in zip(picking.pan_check_ids, (1, 3), strict=True):
            self._fail(check, failed)
        picking.button_validate()
        self.assertEqual(picking.state, "done")
        self.assertEqual(len(picking.pan_check_ids), 2)
        self._stock(self.product, Stock=6, Rejected=4)
