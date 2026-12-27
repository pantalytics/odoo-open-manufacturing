# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.addons.pan_quality.tests.test_quality_failure import FailureCommon
from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import QualityMrpCommon


@tagged("post_install", "-at_install")
class TestFailureMrp(FailureCommon, QualityMrpCommon):
    @classmethod
    def _failing_order(cls, *products, **vals):
        return cls._failing(
            *(products or (cls.table,)),
            **{"picking_type_ids": [(6, 0, cls.make.ids)], **vals},
        )

    def test_two_of_five(self):
        for measure_on in ("product", "line", "operation"):
            table = self.env["product.product"].create(
                {"name": measure_on, "is_storable": True}
            )
            self._bom(table)
            point = self._failing_order(table, measure_on=measure_on)
            order = self._order(table)
            self._fail(order.pan_check_ids, 2)
            order.button_mark_done()
            self.assertEqual(order.state, "done")
            self.assertEqual(order.qty_produced, 5)
            self._stock(table, Stock=3, Rejected=2)
            point.active = False
        self._stock(self.wood, Stock=970)

    def test_step_before_the_quantity_is_known(self):
        """Fewer are made than were looked at: never more to the failure location than there is."""
        self._step(failure_location_ids=self.rejected.ids)
        order = self._order()
        check = order.workorder_ids[0].pan_check_ids
        check.action_fail()
        with self.assertRaisesRegex(UserError, "no more than 5"):
            check._set_failure_location(self.rejected, 6)
        check._set_failure_location(self.rejected, 4)
        order.workorder_ids.button_finish()
        order.qty_producing = 3
        order._set_qty_producing()
        order.move_raw_ids.picked = True
        order.with_context(
            skip_backorder=True, mo_ids_to_backorder=[]
        ).button_mark_done()
        self.assertEqual(order.state, "done")
        self._stock(self.table, Rejected=3)

    def test_lot_and_serial_numbers(self):
        for product in (self.serial, self.unit):
            self._bom(product)
            self._failing_order(product)
        order = self._order(self.serial)
        check = order.pan_check_ids
        check.action_fail()
        with self.assertRaisesRegex(UserError, "enter the lot"):
            check._set_failure_location(self.rejected, 2)
        order.lot_producing_ids = self.env["stock.lot"].create(
            {"name": "L1", "product_id": self.serial.id}
        )
        check._set_failure_location(self.rejected, 2)
        order.button_mark_done()
        self.assertEqual(
            self._lots(self.serial), {("Stock", "L1"): 3, ("Rejected", "L1"): 2}
        )

        order = self._order(self.unit, 3)
        order.lot_producing_ids = self.env["stock.lot"].create(
            [{"name": name, "product_id": self.unit.id} for name in ("S1", "S2", "S3")]
        )
        order.qty_producing = 3
        check = order.pan_check_ids
        check.action_fail()
        with self.assertRaisesRegex(UserError, "choose the lots"):
            check._set_failure_location(self.rejected, 1)
        check._set_failure_location(self.rejected, lots={"S2": 1})
        order.move_raw_ids.picked = True
        order.button_mark_done()
        self.assertEqual(order.state, "done")
        self.assertEqual(
            self._lots(self.unit),
            {("Stock", "S1"): 1, ("Rejected", "S2"): 1, ("Stock", "S3"): 1},
        )

    def test_stored_in_a_step_after(self):
        """Manufacture in three steps: only the good ones are stored."""
        self.warehouse.manufacture_steps = "pbm_sam"
        self.env["stock.quant"]._update_available_quantity(
            self.wood, self.warehouse.pbm_loc_id, 100
        )
        self._failing_order()
        order = self._order()
        self._fail(order.pan_check_ids, 2)
        order.button_mark_done()
        self.assertEqual(order.state, "done")
        store = order.move_finished_ids.move_dest_ids
        self.assertEqual(sum(store.mapped("product_uom_qty")), 3)
        after = self.warehouse.sam_loc_id.name
        self._stock(self.table, reserved=3, **{after: 3, "Rejected": 2})

    def test_backorder(self):
        self._failing_order()
        order = self._order()
        self._fail(order.pan_check_ids, 2)
        order.qty_producing = 3
        order._set_qty_producing()
        order.move_raw_ids.picked = True
        action = order.button_mark_done()
        self.env[action["res_model"]].with_context(**action["context"]).create(
            {}
        ).action_backorder()
        self.assertEqual(order.state, "done")
        self._stock(self.table, Stock=1, Rejected=2)
        rest = order.production_group_id.production_ids - order
        self.assertEqual(rest.pan_check_ids.state, "none")
        rest.pan_check_ids.action_pass()
        rest.button_mark_done()
        self._stock(self.table, Stock=3, Rejected=2)
        self._stock(self.wood, Stock=990)

    def test_subcontractor(self):
        """The order puts all of it with the subcontractor, the receipt takes two of them elsewhere."""
        if "subcontractor_ids" not in self.env["mrp.bom"]._fields:
            return
        vendor = self.env["res.partner"].create({"name": "Vendor"})
        self.env["mrp.bom"].create(
            [
                {
                    "product_tmpl_id": product.product_tmpl_id.id,
                    "type": "subcontract",
                    "subcontractor_ids": vendor.ids,
                    "bom_line_ids": [(0, 0, {"product_id": self.wood.id})],
                }
                for product in (self.product, self.serial)
            ]
        )
        kind = self.warehouse.subcontracting_type_id
        kind.active = True
        self._failing(self.product, self.serial, picking_type_ids=[(6, 0, kind.ids)])
        for product in (self.product, self.serial):
            picking = self._receipt([(product, 5)], confirm=False).sudo()
            picking.partner_id = vendor
            picking.action_confirm()
            if product == self.serial:
                picking.move_line_ids.lot_id = self.env["stock.lot"].create(
                    {"name": "V1", "product_id": product.id}
                )
            order = picking.move_ids.move_orig_ids.production_id
            self.assertEqual(len(order), 1)
            order._pan_sync_checks()
            self._fail(order.pan_check_ids.with_user(self.worker), 2)
            picking.with_user(self.worker).button_validate()
            self.assertEqual((picking.state, order.state), ("done", "done"))
            self.assertEqual(order.qty_produced, 5)
            self._stock(product, Stock=3, Rejected=2)
