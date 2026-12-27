# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models
from odoo.exceptions import ValidationError


class MrpWorkorder(models.Model):
    # hr.mixin: Odoo's way to let somebody without rights on employees choose them.
    _name = "mrp.workorder"
    _inherit = ["mrp.workorder", "hr.mixin"]

    pan_qty_failed = fields.Float(
        "Failed",
        digits="Product Unit",
        copy=False,
        readonly=True,
        help="Made here and not good: the components are used, the next work order does not get them.",
    )

    pan_assigned_employee_ids = fields.Many2many(
        "hr.employee",
        "pan_workorder_employee_rel",
        string="Assigned",
        help="Who is asked to do this work order. On the shop floor it is in their My Work.",
        check_company=True,
    )

    @api.constrains("pan_assigned_employee_ids")
    def _check_pan_assigned(self):
        for workorder in self.sudo():
            wrong = workorder._pan_not_allowed()
            if wrong:
                raise ValidationError(
                    self.env._(
                        "%(name)s cannot work at %(workcenter)s.",
                        name=", ".join(wrong.mapped("name")),
                        workcenter=workorder.workcenter_id.name,
                    )
                )

    def _pan_qty_out(self):
        """How many good ones came out of it, with those of the order this one is a backorder of."""
        self.ensure_one()
        return self.qty_produced + self.qty_reported_from_previous_wo

    def _pan_after(self):
        """The work orders that what comes out of this one goes through."""
        self.ensure_one()
        production = self.production_id
        order = production.workorder_ids
        if not production.allow_workorder_dependencies:
            return order[order.ids.index(self.id) + 1 :]
        found, todo = self.browse(), self.needed_by_workorder_ids
        while todo:
            found |= todo
            todo = todo.needed_by_workorder_ids - found
        return order & found

    def _pan_set_there(self, qty):
        """How many were made already in the order this one is a backorder of. With all of them there is nothing to do."""
        for workorder in self:
            uom = workorder.product_uom_id
            if uom.compare(qty, workorder.qty_reported_from_previous_wo):
                workorder.qty_reported_from_previous_wo = qty
            nothing = uom.compare(qty, workorder.qty_production) >= 0
            if nothing and workorder.state not in ("done", "cancel"):
                workorder.action_cancel()
            elif not nothing and workorder.state == "cancel":
                workorder.state = "ready"

    def _pan_not_allowed(self):
        """Who is assigned here and cannot work at this work center."""
        self.ensure_one()
        allowed = self.workcenter_id.pan_employee_ids
        return self.pan_assigned_employee_ids.filtered(
            lambda e: (
                (allowed and e not in allowed)
                or (e.company_id and e.company_id != self.company_id)
            )
        )

    def _pan_unassign_not_allowed(self):
        """The work center became another one, or its operators did."""
        for workorder in self.sudo():
            wrong = workorder._pan_not_allowed()
            if not wrong or workorder.state in ("done", "cancel"):
                continue
            workorder.pan_assigned_employee_ids -= wrong
            workorder.production_id.message_post(
                body=self.env._(
                    "%(name)s cannot work at %(workcenter)s. Not assigned to %(workorder)s any more.",
                    name=", ".join(wrong.mapped("name")),
                    workcenter=workorder.workcenter_id.name,
                    workorder=workorder.name,
                )
            )

    def write(self, vals):
        result = super().write(vals)
        if "workcenter_id" in vals:
            self._pan_unassign_not_allowed()
        return result

    def _prepare_timeline_vals(self, duration, date_start, date_end=False):
        vals = super()._prepare_timeline_vals(duration, date_start, date_end)
        employee = self._pan_operator_of_new_time(date_end)
        if employee:
            vals["pan_employee_id"] = employee.id
            vals["description"] = self.env._(
                "Time Tracking: %(user)s", user=employee.sudo().name
            )
        return vals

    def _pan_operator_of_new_time(self, date_end):
        """Whose time Odoo books: of who stands at the tablet, or of the user who starts it in the office. Time that is
        filled in afterwards is of the only one who worked here, or was asked to; else somebody has to say it."""
        chosen = self.env["hr.employee"].browse(
            self.env.context.get("pan_employee_id") or []
        )
        if chosen:
            return chosen
        if date_end:
            work = self.sudo()
            people = work.time_ids.pan_employee_id or work.pan_assigned_employee_ids
            return people if len(people) == 1 else chosen
        if "pan_employee_id" in self.env.context:
            return chosen
        return self.env.user.sudo().with_company(self.company_id).employee_id

    def action_pan_shop_floor(self):
        self.ensure_one()
        return {
            "type": "ir.actions.client",
            "tag": "pan_shop_floor.app",
            "name": self.env._("Shop Floor"),
            "params": {"screen": f"order-{self.id}"},
        }
