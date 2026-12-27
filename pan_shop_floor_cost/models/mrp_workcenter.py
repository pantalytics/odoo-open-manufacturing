# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models


class MrpWorkcenter(models.Model):
    _inherit = "mrp.workcenter"

    pan_employee_cost = fields.Boolean(
        "Employee Cost",
        help="Add the hourly cost of who worked to the cost per hour of the work center.",
    )
    pan_cost_per_employee = fields.Float(
        "Cost per Employee",
        help="What an hour of one employee costs here in the planned cost, whoever it will be. "
        "Without it a bill of materials is without the cost of people.",
    )
    pan_same_cost = fields.Boolean(
        "Same for Everybody",
        help="Also the hours that were worked count at this cost, and not at the hourly cost of each employee.",
    )

    _pan_cost_per_employee_positive = models.Constraint(
        "CHECK(pan_cost_per_employee >= 0)",
        "The cost of an employee cannot be negative.",
    )

    def _pan_planned_rate(self):
        """What one person costs in a planned hour. Nothing where nobody said."""
        return self.pan_cost_per_employee if self.pan_employee_cost else 0.0


class MrpWorkcenterProductivity(models.Model):
    _inherit = "mrp.workcenter.productivity"

    pan_hourly_cost = fields.Float(
        "Hourly Cost",
        copy=False,
        groups="hr.group_hr_user",
        help="What an hour of the operator cost when the manufacturing order was closed, in the currency of its company.",
    )

    pan_is_filled_in = fields.Boolean(
        "Filled In",
        readonly=True,
        help="Hours that were typed, or that Odoo booked because nobody timed the work order. How long is known, not when.",
    )

    def _pan_rate(self):
        """What an hour of this operator costs: as it is now, and as it was once the order is closed."""
        self.ensure_one()
        time = self.sudo()
        if time.workorder_id._pan_is_closed():
            return time.pan_hourly_cost
        return time.workorder_id._pan_rate_of(time.pan_employee_id)

    @api.model_create_multi
    def create(self, vals_list):
        times = super().create(vals_list)
        times._pan_keep_rate_of_closed()
        return times

    def write(self, vals):
        result = super().write(vals)
        if "pan_employee_id" in vals:
            self._pan_keep_rate_of_closed()
        return result

    def _pan_keep_rate_of_closed(self):
        """Somebody corrects the time of a closed order: another operator has another cost."""
        for time in self.sudo():
            if time.workorder_id._pan_is_closed():
                rate = time.workorder_id._pan_rate_of(time.pan_employee_id)
                time.pan_hourly_cost = rate
