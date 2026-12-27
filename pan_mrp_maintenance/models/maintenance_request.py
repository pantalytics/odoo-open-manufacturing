# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models
from odoo.exceptions import AccessError
from odoo.tools.misc import clean_context

from .maintenance_time import TYPED
from .mrp_workcenter_productivity import OURS

# What decides whether, where and when the work center has time off.
TIMES = {
    "name",
    "company_id",
    "equipment_id",
    "stage_id",
    "archive",
    "maintenance_type",
    "schedule_date",
    "schedule_end",
    "pan_workcenter_id",
    "pan_workorder_id",
    "pan_block_workcenter",
}
# What we write down ourselves, as the superuser. Nobody else can: the time off of a colleague would go with the request.
OWN = {
    "pan_leave_id",
    "pan_time_over",
    "pan_hours",
    "pan_done_date",
    "pan_downtime_ids",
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
        help="No work orders are planned at the work center during this maintenance, "
        "from a stage with Request Confirmed.",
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
        "archive",
        "pan_block_workcenter",
        "pan_workcenter_id",
        "schedule_date",
        "schedule_end",
        "stage_id",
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

    @api.model
    def default_get(self, fields):
        return super().default_get([name for name in fields if name not in OWN])

    def onchange(self, values, field_names, fields_spec):
        return super().onchange(self._pan_without_own(values), field_names, fields_spec)

    @api.model
    def _pan_without_own(self, vals):
        return {name: value for name, value in vals.items() if name not in OWN}

    def _pan_keep(self, vals):
        """Write down something of our own: past the `write` below, that leaves it out."""
        return super().write(vals)

    @api.model_create_multi
    def create(self, vals_list):
        # Odoo makes the next one of a request that repeats. Somebody decided already that it blocks: any technician can
        # finish the one before it. Nobody typed its time.
        repeat = self.env.context.get("pan_repeat") is OURS
        requests = super().create([self._pan_without_own(vals) for vals in vals_list])
        typed = set() if repeat else TYPED
        if repeat:
            for request, vals in zip(requests, vals_list, strict=True):
                request.sudo()._pan_keep({"pan_hours": vals.get("pan_hours")})
        else:
            requests._pan_check_block()
            requests._pan_note_typed(typed)
        requests._pan_note_done()
        requests._pan_plan_time_off(typed)
        requests._pan_book_downtime(requests.sudo().pan_workcenter_id)
        return requests

    def write(self, vals):
        vals = self._pan_without_own(vals)
        before = {request: request._pan_blocking() for request in self}
        follow = TIMES & vals.keys() and self.env.context.get("pan_planned") is not OURS
        centers = follow and self.sudo().pan_workcenter_id
        result = super(MaintenanceRequest, self.with_context(pan_repeat=OURS)).write(
            vals
        )
        self._pan_check_block(before)
        if follow:
            if "stage_id" in vals:
                self._pan_note_done()
            typed = TYPED & vals.keys()
            self._pan_note_typed(typed)
            self._pan_plan_time_off(typed)
            self._pan_book_downtime(centers | self.sudo().pan_workcenter_id)
        return result

    def unlink(self):
        requests = self.sudo()
        leaves, centers = requests.pan_leave_id, requests.pan_workcenter_id
        requests.pan_downtime_ids.with_context(pan_downtime=OURS).unlink()
        result = super().unlink()
        leaves.unlink()
        self._pan_book_downtime(centers)
        return result

    def _pan_blocking(self):
        """Whether it is to block, whether its stage lets it, where and when, and when again."""
        request = self.sudo()
        again = request.recurring_maintenance and (
            request.repeat_interval,
            request.repeat_unit,
            request.repeat_type,
            request.repeat_until,
        )
        return (
            request.pan_block_workcenter,
            request._pan_holds(),
            (request.pan_workcenter_id, request.schedule_date, request.schedule_end),
            again,
        )

    def _pan_check_block(self, before=None):
        """Any employee can make a request. Who takes a work center out of the planning, or says when, works with either.
        Looks at the requests and not at what was sent: a default blocks as well."""
        if (
            self.env.su
            or self.env.user.has_group("mrp.group_mrp_user")
            or self.env.user.has_group("maintenance.group_equipment_manager")
        ):
            return
        for request in self:
            blocks, holds, where, again = request._pan_blocking()
            blocked, held, place, repeat = (before or {}).get(
                request, (False, False, where, again)
            )
            if (
                (blocks and not blocked)
                or (holds and not held)
                or (blocks and where != place)
                or (blocks and again and again != repeat)
            ):
                raise AccessError(
                    self.env._("You are not allowed to block a work center.")
                )

    def _pan_holds(self):
        """The work center is to be blocked, whether there is a time yet or not."""
        self.ensure_one()
        return bool(
            self.pan_block_workcenter
            and self.pan_workcenter_id
            and not self.archive
            and self.stage_id.pan_confirmed
            and not self.stage_id.done
        )

    def _pan_blocks(self):
        return bool(
            self._pan_holds()
            and self.schedule_date
            and self.schedule_end
            and self.schedule_date < self.schedule_end
        )

    def _pan_plan_time_off(self, typed=frozenset()):
        """The time off of the work center is as the request says now: Odoo's planning goes around it.

        :param typed: which of its times somebody just typed
        """
        for request in self.sudo():
            if not request._pan_holds():
                request.pan_leave_id.unlink()
                continue
            request._pan_find_time(typed)
            leave = request.pan_leave_id
            values = {
                "name": request.name,
                "resource_id": request.pan_workcenter_id.resource_id.id,
                "date_from": request.schedule_date,
                "date_to": request.schedule_end,
                "time_type": "leave",
            }
            if leave:
                leave.write(values)
                continue
            # A default for a request is none for its time off.
            context = clean_context(self.env.context)
            leave = leave.with_context(context).with_company(request.company_id)
            request._pan_keep({"pan_leave_id": leave.create(values).id})

    def _need_new_activity(self, vals):
        return super()._need_new_activity(vals) or vals.get("pan_workcenter_id")

    def _get_activity_note(self):
        note = super()._get_activity_note()
        center = self.sudo().pan_workcenter_id  # a technician may not read those
        if note or not center:
            return note
        return self.env._("Request planned for %s", center._get_html_link())
