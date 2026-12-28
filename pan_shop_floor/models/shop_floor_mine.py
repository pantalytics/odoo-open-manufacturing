# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, models

from .shop_floor import LIMIT


class PanShopFloor(models.AbstractModel):
    """The work orders that are assigned to who stands at the tablet."""

    _inherit = "pan.shop.floor"

    @api.model
    def _mine_domain(self, employee):
        return [("pan_assigned_employee_ids", "in", employee.ids)]

    @api.model
    def _is_mine(self, workorder, employee):
        return bool(employee) and employee in workorder.sudo().pan_assigned_employee_ids

    @api.model
    def _my_work(self, operator):
        """Over all work centers, what runs first."""
        Workorder = found = self.env["mrp.workorder"]
        for company in self.env.companies:
            floor = self.with_company(company)
            employee = floor._employee(operator, strict=False)
            if employee:
                found |= Workorder.search(
                    [
                        *self._mine_domain(employee),
                        ("production_id.company_id", "=", company.id),
                        (
                            "production_state",
                            "in",
                            ("confirmed", "progress", "to_close"),
                        ),
                        ("state", "!=", "cancel"),
                    ]
                )
        found = found.filtered(lambda w: w.state != "done" or self._is_to_close(w))
        return [
            {**self._card(workorder), "workcenter": workorder.workcenter_id.name}
            for workorder in self._in_order(found)[:LIMIT]
        ]
