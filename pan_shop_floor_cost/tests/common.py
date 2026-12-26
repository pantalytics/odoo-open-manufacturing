# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from datetime import timedelta

from odoo import fields
from odoo.addons.pan_shop_floor.tests.common import ShopFloorCommon


class LabourCommon(ShopFloorCommon):
    """A table takes 2 wood of 1.00. An hour at the saw is 60.00, of Ann 30.00 and of Bob 20.00. Painting is free."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.ann, cls.bob = cls.env["hr.employee"].create(
            [
                {"name": "Ann", "hourly_cost": 30, "barcode": "BADGE1"},
                {"name": "Bob", "hourly_cost": 20, "barcode": "BADGE2"},
            ]
        )
        cls.saw_center.write({"costs_hour": 60, "pan_employee_cost": True})
        category = cls.env["product.category"].create(
            {"name": "Average", "property_cost_method": "average"}
        )
        (cls.wood | cls.table).categ_id = category
        cls.wood.standard_price = 1
        cls.begin = fields.Datetime.now().replace(microsecond=0) - timedelta(days=2)

    def _time(self, workorder, employee, start, end, **vals):
        """Hours after the begin."""
        return self.env["mrp.workcenter.productivity"].create(
            {
                "workorder_id": workorder.id,
                "workcenter_id": workorder.workcenter_id.id,
                "pan_employee_id": employee and employee.id,
                "date_start": self.begin + timedelta(hours=start),
                "date_end": self.begin + timedelta(hours=end),
                "loss_id": self.env.ref("mrp.block_reason7").id,
                **vals,
            }
        )

    def _close(self, order, quantity=None):
        order.qty_producing = quantity or order.product_qty
        order._set_qty_producing()
        order.with_context(skip_backorder=True).button_mark_done()
        self.assertEqual(order.state, "done")
        return order.move_finished_ids
