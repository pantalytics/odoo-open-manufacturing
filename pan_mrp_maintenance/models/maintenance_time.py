# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from datetime import timedelta

from pytz import timezone, utc

from odoo import fields, models
from odoo.exceptions import UserError
from odoo.tools.date_utils import localized
from odoo.tools.misc import format_datetime

from .mrp_workcenter_productivity import OURS

TYPED = frozenset({"schedule_date", "schedule_end"})
HOUR = timedelta(hours=1)  # what Odoo makes of a date without an end


class MaintenanceRequest(models.Model):
    """When a request is, once it blocks its work center. All rules are here (decisions 76 and 77 in docs/DESIGN.md):

    ====================================  ==========================  ==========================
    the time                              corrective                  preventive
    ====================================  ==========================  ==========================
    none                                  now                         first free moment
    cleared while it blocks               first free moment           first free moment
    begun                                 stays                       stays
    over, typed just now                  stays                       stays
    over, typed before it blocks          stays                       first free moment from now
    still to come                         stays, or the first free moment after it if it is taken
    ====================================  ==========================  ==========================

    A breakdown lasts until it is finished. Only an end that was over when somebody typed it is the end. The hour that
    Odoo makes of a date without an end is not typed. However it moves, it takes the working hours it had when it was
    typed.
    """

    _inherit = "maintenance.request"

    pan_time_over = fields.Boolean(
        "Time Was Over", copy=False, readonly=True, help="When it was given."
    )
    pan_hours = fields.Float("Working Hours", readonly=True)

    def _pan_note_typed(self, typed):
        """Somebody typed a time: whether it was over by then, and how long it takes."""
        now = fields.Datetime.now()
        for request in self.sudo():
            start, end = request.schedule_date, request.schedule_end
            if not typed:
                continue
            if not start or not end:  # cleared: it still takes as long
                request._pan_keep({"pan_time_over": False})
                continue
            by_odoo = "schedule_date" in typed and end == start + HOUR
            request._pan_keep(
                {
                    "pan_time_over": end <= now and not by_odoo,
                    "pan_hours": request._pan_hours_between(start, end),
                }
            )

    def _pan_real_end(self):
        """Until when a breakdown lasted, or is to last."""
        if self.pan_done_date and not self.pan_time_over:
            return self.pan_done_date
        return self.schedule_end

    def _pan_find_time(self, typed):
        """The table above."""
        now = fields.Datetime.now()
        leave, center = self.pan_leave_id, self.pan_workcenter_id
        corrective = self.maintenance_type == "corrective"
        planned, end = self.schedule_date, self.schedule_end
        if planned and (not end or end <= planned):
            end = planned + HOUR
        if not self.pan_hours:  # from before this was written down, or without a time
            known = (planned, end) if planned else (leave.date_from, leave.date_to)
            hours = self._pan_hours_between(*known) if all(known) else 1
            self._pan_keep({"pan_hours": hours})
        start, why = planned, False
        if not planned and corrective and not leave:
            start = now.replace(second=0)
            end = start + HOUR
        elif not planned:
            start, end = self._pan_first_free(now.replace(second=0))
            why = self.env._("Planned at the first free moment.")
        elif end <= now and not (corrective or typed or leave):
            start, end = self._pan_first_free(now.replace(second=0))
            why = self.env._("The planned time was over: planned from now.")
        elif planned > now and (leave.resource_id, leave.date_from, leave.date_to) != (
            center.resource_id,
            planned,
            end,
        ):
            center._pan_lock()
            if self._pan_taken(planned, end):
                start, end = self._pan_first_free(planned)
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

    def copy(self, default=None):
        """The next one of a request that repeats takes as long: Odoo counts the nights and the weekend in it as well."""
        start = default and default.get("schedule_date")
        repeat = self.env.context.get("pan_repeat") is OURS
        if repeat and start and self.pan_hours and self.sudo().pan_block_workcenter:
            default = {**default, "schedule_end": self.sudo()._pan_end(start)}
        return super().copy(default)

    def _pan_open(self, start, end):
        """When the work center works in this time, whatever is planned or off. In the time zone of its working hours,
        as Odoo plans; the resource has one too."""
        resource = self.pan_workcenter_id.resource_id
        calendar = resource.calendar_id
        if not calendar:
            return []
        intervals = calendar._attendance_intervals_batch(
            localized(start), localized(end), resource, tz=timezone(calendar.tz)
        )[resource.id]
        return [
            tuple(moment.astimezone(utc).replace(tzinfo=None) for moment in interval)
            for interval in ((begin, stop) for begin, stop, _record in intervals)
        ]

    def _pan_hours_between(self, start, end):
        """Working hours; all of them when the work center is closed then."""
        worked = sum(
            (stop - begin for begin, stop in self._pan_open(start, end)), timedelta()
        )
        minutes = round(worked.total_seconds() / 60)
        return (minutes or (end - start).total_seconds() / 60) / 60

    def _pan_length(self):
        return timedelta(minutes=round(self.pan_hours * 60, 2))

    def _pan_end(self, start):
        """When it is ready if it begins then."""
        left = self._pan_length()
        if not self._pan_open(start, start + left):
            return start + left
        for week in range(100):
            since = start + timedelta(weeks=week)
            for begin, stop in self._pan_open(since, since + timedelta(weeks=1)):
                if stop - begin >= left - timedelta(seconds=1):
                    return begin + left
                left -= stop - begin
        return start + self._pan_length()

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

    def _pan_first_free(self, start):
        """As Odoo finds it for a work order: in the working hours, around what is there already."""
        center, length = self.pan_workcenter_id, self._pan_length()
        center._pan_lock()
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
