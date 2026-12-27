# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models


class MrpRoutingWorkcenter(models.Model):
    _inherit = "mrp.routing.workcenter"

    pan_employee_ratio = fields.Float(
        "Employees",
        default=1.0,
        help="How many people this operation takes, in its planned cost.",
    )

    _pan_employee_ratio_positive = models.Constraint(
        "CHECK(pan_employee_ratio >= 0)",
        "An operation cannot take less than no people.",
    )

    @api.depends(
        "time_total",
        "workcenter_id",
        "workcenter_id.costs_hour",
        "workcenter_id.pan_employee_cost",
        "workcenter_id.pan_cost_per_employee",
        "pan_employee_ratio",
    )
    @api.depends_context(
        "product", "quantity", "unit", "workcenter", "pan_without_people"
    )
    def _compute_cost(self):
        super()._compute_cost()
        if self.env.context.get("pan_without_people"):
            return
        for operation in self:
            operation.cost += operation._pan_people_cost()

    def _pan_people_cost(self):
        """Of its planned time, on top of the work center."""
        self.ensure_one()
        return self.time_total / 60 * self._pan_people_per_hour()

    def _pan_people_per_hour(self):
        return self.workcenter_id._pan_planned_rate() * self.pan_employee_ratio
