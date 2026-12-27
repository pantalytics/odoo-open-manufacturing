# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models
from odoo.exceptions import ValidationError


class MrpWorkcenter(models.Model):
    # hr.mixin: Odoo's way to let somebody without rights on employees choose them.
    _name = "mrp.workcenter"
    _inherit = ["mrp.workcenter", "hr.mixin"]

    pan_employee_ids = fields.Many2many(
        "hr.employee",
        "pan_workcenter_employee_rel",
        string="Allowed Operators",
        help="Who can work here on the shop floor. Empty: everybody.",
        check_company=True,
        # Without the only one, who left, it would be open to everybody.
        context={"active_test": False},
    )

    def write(self, vals):
        result = super().write(vals)
        if "pan_employee_ids" in vals:
            self.env["mrp.workorder"].sudo().search(
                [
                    ("workcenter_id", "in", self.ids),
                    ("state", "not in", ("done", "cancel")),
                    ("pan_assigned_employee_ids", "!=", False),
                ]
            )._pan_unassign_not_allowed()
        return result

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

    @api.model_create_multi
    def create(self, vals_list):
        times = super().create(vals_list)
        times._pan_check_operator()
        return times

    def write(self, vals):
        result = super().write(vals)
        if "pan_employee_id" in vals:
            self._pan_check_operator()
        return result

    def _pan_check_operator(self):
        """Somebody of a sister company may help out, but only who has that company books it: the cost of the order says
        what that person costs. Who is on the work order already is in there: finishing it may split their time. Not a
        constraint, as Odoo runs those with all rights."""
        if self.env.su:
            return
        for time in self.sudo():
            employee = time.pan_employee_id
            company = employee.company_id
            if (
                company
                and company not in self.env.user.company_ids
                and employee not in (time.workorder_id.time_ids - time).pan_employee_id
            ):
                raise ValidationError(
                    self.env._(
                        "Choose an operator of %s.",
                        (time.workorder_id.company_id or time.company_id).name,
                    )
                )

    @api.constrains("workorder_id")
    def _check_open_time_ids(self):
        """One open time per operator, where Odoo says per user: at a tablet several operators share one."""
        for workorder in self.workorder_id:
            open_times = self.search(
                [("workorder_id", "=", workorder.id), ("date_end", "=", False)]
            )
            # An employee is one person at every tablet; without one it is the user.
            people = [time.pan_employee_id or time.user_id for time in open_times]
            if len(people) != len(set(people)):
                raise ValidationError(
                    self.env._(
                        "%s cannot be started twice by the same operator.",
                        workorder.display_name,
                    )
                )
