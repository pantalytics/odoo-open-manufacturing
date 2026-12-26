# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models
from odoo.exceptions import ValidationError


class MrpWorkcenter(models.Model):
    _inherit = "mrp.workcenter"

    pan_employee_ids = fields.Many2many(
        "hr.employee",
        "pan_workcenter_employee_rel",
        string="Allowed Operators",
        help="Who can work here on the shop floor. Empty: everybody.",
        check_company=True,
    )

    def action_pan_shop_floor(self):
        self.ensure_one()
        return {
            "type": "ir.actions.client",
            "tag": "pan_shop_floor.app",
            "name": self.env._("Shop Floor"),
            "params": {"screen": f"center-{self.id}"},
        }


class MrpWorkcenterProductivity(models.Model):
    _inherit = "mrp.workcenter.productivity"

    pan_employee_id = fields.Many2one(
        "hr.employee", "Operator", index="btree_not_null", ondelete="restrict"
    )

    @api.constrains("workorder_id")
    def _check_open_time_ids(self):
        """One open time per operator, where Odoo says per user: at a tablet several operators share one."""
        for workorder in self.workorder_id:
            twice = self._read_group(
                [("workorder_id", "=", workorder.id), ("date_end", "=", False)],
                ["user_id", "pan_employee_id"],
                having=[("__count", ">", 1)],
            )
            if twice:
                raise ValidationError(
                    self.env._(
                        "%s cannot be started twice by the same operator.",
                        workorder.display_name,
                    )
                )
