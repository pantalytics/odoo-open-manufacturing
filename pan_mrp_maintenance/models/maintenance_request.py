# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools.misc import format_datetime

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

    @api.model_create_multi
    def create(self, vals_list):
        requests = super().create(vals_list)
        # Of the repeat of a request somebody decided already that it blocks: any technician can finish the one before it.
        if self.env.context.get("pan_repeat") is not OURS:
            requests._pan_check_block()
        requests._pan_note_over()
        requests._pan_note_done()
        requests._pan_plan_time_off()
        requests._pan_book_downtime(requests.sudo().pan_workcenter_id)
        return requests

    def write(self, vals):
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
            chosen = {"schedule_date", "schedule_end"} & vals.keys()
            if chosen:
                self._pan_note_over()
            self._pan_plan_time_off(chosen)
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

    def _pan_plan_time_off(self, chosen=True):
        """The time off of the work center is as the request says now: Odoo's planning goes around it.

        chosen: somebody just gave the time, so one that is over is what happened. Else it is a plan nobody kept."""
        for request in self.sudo():
            if not request._pan_holds():
                request.pan_leave_id.unlink()
                continue
            request._pan_find_time(chosen)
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
            else:
                request.pan_leave_id = leave.with_company(request.company_id).create(
                    values
                )

    def _pan_find_time(self, chosen):
        """At the planned time, or the first free moment after it. What began already stays: it is what happened. Of
        preventive maintenance whose time went by before it was confirmed nothing happened: that is planned from now."""
        now = fields.Datetime.now()
        leave, center = self.pan_leave_id, self.pan_workcenter_id
        planned, end = self.schedule_date, self.schedule_end
        if planned and (not end or end <= planned):
            end = planned + timedelta(hours=1)
        start, why = planned, False
        missed = (
            planned
            and end <= now
            and not chosen
            and not leave
            and self.maintenance_type != "corrective"
        )
        if not planned or missed:
            center._pan_lock()
            length = self._pan_length(
                planned or leave.date_from, end if planned else leave.date_to
            )
            start, end = self._pan_first_free(now.replace(second=0), length)
            why = (
                self.env._("The planned time was over: planned from now.")
                if missed
                else self.env._("Planned at the first free moment.")
            )
        elif planned > now and (leave.resource_id, leave.date_from, leave.date_to) != (
            center.resource_id,
            planned,
            end,
        ):
            center._pan_lock()
            if self._pan_taken(planned, end):
                start, end = self._pan_first_free(
                    planned, self._pan_length(planned, end)
                )
                why = self.env._(
                    "%(center)s was not free at %(date)s: planned at the first free moment.",
                    center=center.name,
                    date=format_datetime(self.env, planned, dt_format="short"),
                )
        if (start, end) != (self.schedule_date, self.schedule_end):
            self.with_context(pan_planned=OURS).write(
                {"schedule_date": start, "schedule_end": end}
            )
        if why:
            self._message_log(body=why)

    def _pan_length(self, start, end):
        """How long it takes. Over a night only the working hours: that is how it was planned, or it would get longer
        each time it is moved."""
        if not start or not end:
            return timedelta(hours=1)
        length = end - start
        if start.date() != end.date():
            center = self.pan_workcenter_id
            days = center._get_work_days_data_batch(start, end, compute_leaves=False)
            hours = days[center.id]["hours"]
            length = timedelta(minutes=round(hours * 60)) or length
        return length

    def _pan_taken(self, start, end):
        """What is planned at the work center in this time: work orders, time off, other maintenance that blocks it."""
        center = self.pan_workcenter_id
        leaves = self.env["resource.calendar.leaves"].search(
            [
                ("id", "!=", self.pan_leave_id.id),
                ("resource_id", "in", [False, center.resource_id.id]),
                ("calendar_id", "in", [False, center.resource_calendar_id.id]),
                ("date_from", "<", end),
                ("date_to", ">", start),
            ]
        )
        return leaves.filtered(
            lambda leave: (
                leave.resource_id
                or not center.company_id
                or leave.company_id in (center.company_id, self.env["res.company"])
            )
        )

    def _pan_first_free(self, start, length):
        """As Odoo finds it for a work order: in the working hours, around what is there already."""
        center = self.pan_workcenter_id
        if not center.resource_calendar_id:
            while taken := self._pan_taken(start, start + length):
                start = max(taken.mapped("date_to"))
            return start, start + length
        self.pan_leave_id.unlink()  # it would be in its own way
        start, end = center._get_first_available_slot(
            start, length.total_seconds() / 60
        )
        if not start:
            raise UserError(
                self.env._("There is no free moment at %s to plan this.", center.name)
            )
        return start, end

    def _need_new_activity(self, vals):
        return super()._need_new_activity(vals) or vals.get("pan_workcenter_id")

    def _get_activity_note(self):
        note = super()._get_activity_note()
        center = self.sudo().pan_workcenter_id  # a technician may not read those
        if note or not center:
            return note
        return self.env._("Request planned for %s", center._get_html_link())
