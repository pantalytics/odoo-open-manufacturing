# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models
from odoo.exceptions import AccessError

# What decides whether, where and when the work center has time off.
TIMES = {
    "name",
    "company_id",
    "equipment_id",
    "stage_id",
    "archive",
    "schedule_date",
    "schedule_end",
    "pan_workcenter_id",
    "pan_workorder_id",
    "pan_block_workcenter",
}


class MaintenanceRequest(models.Model):
    _inherit = "maintenance.request"

    pan_workcenter_id = fields.Many2one(
        "mrp.workcenter",
        "Work Center",
        compute="_compute_pan_workcenter_id",
        store=True,
        readonly=False,
        check_company=True,
        index="btree_not_null",
        tracking=True,
    )
    pan_production_id = fields.Many2one(
        "mrp.production",
        "Manufacturing Order",
        compute="_compute_pan_production_id",
        store=True,
        readonly=False,
        check_company=True,
        index="btree_not_null",
        copy=False,
    )
    pan_workorder_id = fields.Many2one(
        "mrp.workorder",
        "Work Order",
        domain="[('production_id', '=?', pan_production_id)]",
        check_company=True,
        index="btree_not_null",
        copy=False,
    )
    pan_block_workcenter = fields.Boolean(
        "Block Work Center",
        tracking=True,
        help="No work orders are planned at the work center during this maintenance.",
    )
    pan_leave_id = fields.Many2one(
        "resource.calendar.leaves", "Time Off", copy=False, readonly=True
    )
    pan_planned_count = fields.Integer(
        "Planned Work Orders",
        compute="_compute_pan_planned_count",
        compute_sudo=True,
    )

    @api.depends("equipment_id", "pan_workorder_id")
    def _compute_pan_workcenter_id(self):
        """Where the equipment stands when it is chosen. Moving it later does not move what was done to it."""
        for request in self:
            request.pan_workcenter_id = (
                request.sudo().equipment_id.pan_workcenter_id
                or request.sudo().pan_workorder_id.workcenter_id
                or request.pan_workcenter_id
            )

    @api.depends("pan_workorder_id")
    def _compute_pan_production_id(self):
        for request in self:
            order = request.sudo().pan_workorder_id.production_id
            request.pan_production_id = order or request.pan_production_id

    @api.onchange("pan_production_id")
    def _onchange_pan_production_id(self):
        if self.pan_workorder_id.production_id != self.pan_production_id:
            self.pan_workorder_id = False

    @api.depends(
        "pan_block_workcenter", "pan_workcenter_id", "schedule_date", "schedule_end"
    )
    def _compute_pan_planned_count(self):
        for request in self:
            domain = request._pan_planned_domain()
            request.pan_planned_count = domain and self.env[
                "mrp.workorder"
            ].search_count(domain)

    def _pan_planned_domain(self):
        """The work orders that are planned in the time the work center is off: somebody has to move them."""
        self.ensure_one()
        if not self._pan_blocks():
            return False
        return [
            ("workcenter_id", "=", self.pan_workcenter_id.id),
            ("state", "not in", ("done", "cancel")),
            ("leave_id", "!=", False),
            ("date_start", "<", self.schedule_end),
            ("date_finished", ">", self.schedule_date),
        ]

    def action_pan_planned(self):
        self.ensure_one()
        action = self.env["ir.actions.act_window"]._for_xml_id("mrp.mrp_workorder_todo")
        return {
            **action,
            "domain": self._pan_planned_domain() or [("id", "=", False)],
            "context": {},
        }

    @api.model
    def _pan_new(self, defaults):
        """A form for a new request."""
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Maintenance Request"),
            "res_model": "maintenance.request",
            "view_mode": "form",
            "views": [(False, "form")],
            "context": defaults,
        }

    @api.model_create_multi
    def create(self, vals_list):
        self._pan_check_block(vals_list)
        requests = super().create(vals_list)
        requests._pan_plan_time_off()
        return requests

    def write(self, vals):
        self._pan_check_block([vals])
        result = super().write(vals)
        if TIMES & vals.keys():
            self._pan_plan_time_off()
        return result

    def unlink(self):
        leaves = self.sudo().pan_leave_id
        result = super().unlink()
        leaves.unlink()
        return result

    @api.model
    def _pan_check_block(self, vals_list):
        """Any employee can make a request. Who takes a work center out of the planning works with either."""
        if (
            any(vals.get("pan_block_workcenter") for vals in vals_list)
            and not self.env.su
            and not self.env.user.has_group("mrp.group_mrp_user")
            and not self.env.user.has_group("maintenance.group_equipment_manager")
        ):
            raise AccessError(self.env._("You are not allowed to block a work center."))

    def _pan_blocks(self):
        self.ensure_one()
        return bool(
            self.pan_block_workcenter
            and self.pan_workcenter_id
            and self.schedule_date
            and self.schedule_end
            and self.schedule_date < self.schedule_end
            and not self.archive
            and not self.stage_id.done
        )

    def _pan_plan_time_off(self):
        """The time off of the work center is as the request says now: Odoo's planning goes around it."""
        for request in self.sudo():
            leave = request.pan_leave_id
            if not request._pan_blocks():
                leave.unlink()
                continue
            values = {
                "name": request.name,
                "resource_id": request.pan_workcenter_id.resource_id.id,
                "date_from": request.schedule_date,
                "date_to": request.schedule_end,
                "time_type": "leave",
            }
            if leave:
                leave.write(values)
            else:
                request.pan_leave_id = leave.with_company(request.company_id).create(
                    values
                )

    def _need_new_activity(self, vals):
        return super()._need_new_activity(vals) or vals.get("pan_workcenter_id")

    def _get_activity_note(self):
        note = super()._get_activity_note()
        if note or not self.pan_workcenter_id:
            return note
        return self.env._(
            "Request planned for %s", self.pan_workcenter_id._get_html_link()
        )
