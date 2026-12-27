# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.tests import tagged

from .test_failure import FailureCommon, QualityMrpCommon


@tagged("post_install", "-at_install")
class TestFailureUnit(FailureCommon, QualityMrpCommon):
    """An order in another unit than the product, by-products and kits."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.dozen = cls.env.ref("uom.product_uom_dozen")

    def _failing_order(self, *products, **vals):
        return self._failing(
            *products, picking_type_ids=[(6, 0, self.make.ids)], **vals
        )

    def _dozens(self, quantity=2):
        order = self.env["mrp.production"].create(
            {
                "product_id": self.table.id,
                "product_qty": quantity,
                "product_uom_id": self.dozen.id,
            }
        )
        order.action_confirm()
        return order.with_user(self.operator)

    def _unbuild(self, order, quantity):
        unbuild = self.env["mrp.unbuild"].create(
            {
                "product_id": order.product_id.id,
                "mo_id": order.id,
                "product_qty": quantity,
                "product_uom_id": order.product_uom_id.id,
            }
        )
        unbuild.action_unbuild()
        return unbuild

    def test_dozens(self):
        self._failing_order(self.table)
        order = self._dozens()
        self._fail(order.pan_check_ids, 5)
        order.button_mark_done()
        self.assertEqual(order.state, "done")
        self.assertEqual(order.qty_produced, 2)
        self.assertEqual(
            sum(order.move_finished_ids.mapped("product_qty")), 24, "19 and 5"
        )
        self._stock(self.table, Stock=19, Rejected=5)
        self._stock(self.wood, Stock=952)
        self._unbuild(order.sudo(), 1)
        self._stock(self.table, Stock=7, Rejected=5)
        self._stock(self.wood, Stock=976)

    def test_all_of_the_dozens(self):
        self._failing_order(self.table)
        order = self._dozens()
        self._fail(order.pan_check_ids)
        order.button_mark_done()
        self.assertEqual(order.qty_produced, 2)
        self._stock(self.table, Rejected=24)

    def test_dozens_with_a_backorder(self):
        self._failing_order(self.table)
        order = self._dozens()
        self._fail(order.pan_check_ids, 5)
        order.qty_producing = 1
        order._set_qty_producing()
        order.move_raw_ids.picked = True
        action = order.button_mark_done()
        self.env[action["res_model"]].with_context(**action["context"]).create(
            {}
        ).action_backorder()
        self.assertEqual((order.state, order.qty_produced), ("done", 1))
        self._stock(self.table, Stock=7, Rejected=5)
        rest = order.production_group_id.production_ids - order
        self.assertEqual(rest.product_qty, 1)
        rest.pan_check_ids.action_pass()
        rest.button_mark_done()
        self.assertEqual(rest.qty_produced, 1)
        self._stock(self.table, Stock=19, Rejected=5)
        self._stock(self.wood, Stock=952)

    def test_by_product(self):
        """By the dozen, and with a share of the cost: that does not count twice."""
        dust = self.env["product.product"].create({"name": "Dust", "is_storable": True})
        self.bom.byproduct_ids = [
            (
                0,
                0,
                {
                    "product_id": dust.id,
                    "product_qty": 1,
                    "product_uom_id": self.dozen.id,
                    "cost_share": 60,
                },
            )
        ]
        self._failing_order(dust)
        order = self._order(quantity=1)
        self._fail(order.pan_check_ids, 3)
        order.button_mark_done()
        self.assertEqual((order.state, order.qty_produced), ("done", 1))
        self._stock(dust, Stock=9, Rejected=3)
        moves = order.move_byproduct_ids.sorted("quantity")
        self.assertEqual(moves.mapped("quantity"), [3, 9])
        self.assertEqual(moves.mapped("cost_share"), [15, 45])

    def test_value(self):
        """Only with mrp_account: what failed is worth what it cost, and the total stays the same."""
        if "extra_cost" not in self.env["mrp.production"]._fields:
            return
        self.table.categ_id = self.env["product.category"].create(
            {"name": "Average", "property_cost_method": "average"}
        )
        self.wood.standard_price = 3
        self.workcenter.costs_hour = self.workcenter_2.costs_hour = 0
        self._failing_order(self.table)
        order = self._dozens()
        self._fail(order.pan_check_ids, 5)
        order.button_mark_done()
        moves = order.sudo().move_finished_ids.sorted("quantity")
        self.assertEqual(moves.mapped("product_qty"), [5, 19])
        self.assertEqual(moves.mapped("value"), [30, 114])
        self.assertEqual(self.table.standard_price, 6)

    def test_kit(self):
        """A kit in a delivery in two steps: the part of it that failed is picked again."""
        kit = self.env["product.product"].create({"name": "Kit", "is_storable": True})
        self.env["mrp.bom"].create(
            {
                "product_tmpl_id": kit.product_tmpl_id.id,
                "type": "phantom",
                "bom_line_ids": [
                    (0, 0, {"product_id": self.table.id, "product_qty": 1}),
                    (0, 0, {"product_id": self.wood.id, "product_qty": 2}),
                ],
            }
        )
        self.env["stock.quant"]._update_available_quantity(self.table, self.stock, 9)
        self.warehouse.delivery_steps = "pick_ship"
        self._failing(
            self.wood, picking_type_ids=[(6, 0, self.warehouse.pick_type_id.ids)]
        )
        rule = self.env["stock.rule"]
        customer = self.env.ref("stock.stock_location_customers")
        rule.run(
            [
                rule.Procurement(
                    kit,
                    5,
                    kit.uom_id,
                    customer,
                    "Kit order",
                    "Kit order",
                    self.company,
                    {"warehouse_id": self.warehouse},
                )
            ]
        )
        pick = self.env["stock.picking"].search([("origin", "=", "Kit order")])
        pick.action_assign()
        pick = pick.with_user(self.worker)
        self._fail(pick.pan_check_ids, 3)
        pick.button_validate()
        self.assertEqual(pick.state, "done")
        backorder = pick.backorder_ids
        self.assertEqual(backorder.move_ids.product_id, self.wood)
        self.assertEqual(backorder.move_ids.product_uom_qty, 3)
        self.assertEqual(backorder.move_ids.bom_line_id.bom_id.type, "phantom")

    def test_subcontractor_in_dozens(self):
        if "subcontractor_ids" not in self.env["mrp.bom"]._fields:
            return
        vendor = self.env["res.partner"].create({"name": "Vendor"})
        self.env["mrp.bom"].create(
            {
                "product_tmpl_id": self.product.product_tmpl_id.id,
                "type": "subcontract",
                "subcontractor_ids": vendor.ids,
                "bom_line_ids": [(0, 0, {"product_id": self.wood.id})],
            }
        )
        kind = self.warehouse.subcontracting_type_id
        kind.active = True
        self._failing(picking_type_ids=[(6, 0, kind.ids)])
        picking = self._receipt([(self.product, 2)], confirm=False).sudo()
        picking.partner_id = vendor
        picking.move_ids.product_uom = self.dozen
        picking.action_confirm()
        order = picking.move_ids.move_orig_ids.production_id
        order._pan_sync_checks()
        self._fail(order.pan_check_ids.with_user(self.worker), 5)
        picking.with_user(self.worker).button_validate()
        self.assertEqual((picking.state, order.state), ("done", "done"))
        self.assertFalse(picking.backorder_ids)
        self.assertEqual(
            order.product_uom_id._compute_quantity(
                order.qty_produced, self.product.uom_id
            ),
            24,
        )
        self._stock(self.product, Stock=19, Rejected=5)
        # All of it came from the subcontractor, so all of it can go back.
        wizard = (
            self.env["stock.return.picking"]
            .with_context(active_id=picking.id, active_model="stock.picking")
            .create({"picking_id": picking.id})
        )
        self.assertEqual(
            sum(wizard.product_return_moves.move_id.mapped("product_qty")), 24
        )
