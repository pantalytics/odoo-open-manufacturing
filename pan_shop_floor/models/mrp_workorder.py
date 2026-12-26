# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import fields, models


class MrpWorkorder(models.Model):
    _inherit = "mrp.workorder"

    pan_qty_failed = fields.Float(
        "Failed",
        digits="Product Unit",
        copy=False,
        readonly=True,
        help="Made here and not good: the components are used, the next work order does not get them.",
    )

    def _prepare_timeline_vals(self, duration, date_start, date_end=False):
        vals = super()._prepare_timeline_vals(duration, date_start, date_end)
        employee = self.env["hr.employee"].browse(
            self.env.context.get("pan_employee_id") or []
        )
        if employee:
            vals["pan_employee_id"] = employee.id
            vals["description"] = self.env._(
                "Time Tracking: %(user)s", user=employee.sudo().name
            )
        return vals

    def action_pan_shop_floor(self):
        self.ensure_one()
        return {
            "type": "ir.actions.client",
            "tag": "pan_shop_floor.app",
            "name": self.env._("Shop Floor"),
            "params": {"screen": f"order-{self.id}"},
        }
