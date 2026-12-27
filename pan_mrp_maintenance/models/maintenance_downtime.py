# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from datetime import datetime
from itertools import zip_longest

from odoo import api, fields, models
from odoo.tools.intervals import Intervals

from .mrp_workcenter_productivity import BLOCKS, OURS


class MaintenanceRequest(models.Model):
    """The time a work center was down for a breakdown, in Odoo's own productivity records."""

    _inherit = "maintenance.request"

    pan_done_date = fields.Datetime("Finished At", copy=False, readonly=True)
    pan_time_over = fields.Boolean(
        "Time Was Over", copy=False, readonly=True, help="When it was given."
    )
    pan_downtime_ids = fields.One2many(
        "mrp.workcenter.productivity", "pan_maintenance_id", "Downtime", readonly=True
    )

    def _pan_note_over(self):
        """A time that is over when somebody gives it is what happened. Any other is a plan, and ends when it is finished."""
        now = fields.Datetime.now()
        for request in self.sudo():
            end = request.schedule_date and request.schedule_end
            over = bool(end and end <= now)
            if request.pan_time_over != over:
                request.pan_time_over = over

    def _pan_note_done(self):
        """When it was finished: Odoo keeps only the day."""
        for request in self.sudo():
            if request.stage_id.done and not request.pan_done_date:
                request.pan_done_date = fields.Datetime.now()
            elif not request.stage_id.done and request.pan_done_date:
                request.pan_done_date = False

    @api.model
    def _pan_down_domain(self):
        """Breakdowns that began. What was finished before this was counted has no moment, and stays out."""
        return [
            ("maintenance_type", "=", "corrective"),
            ("pan_block_workcenter", "=", True),
            ("pan_workcenter_id", "!=", False),
            ("archive", "=", False),
            ("schedule_date", "<=", fields.Datetime.now()),
            ("schedule_end", "!=", False),
            "|",
            "&",
            ("stage_id.done", "=", True),
            ("pan_done_date", "!=", False),
            "&",
            ("stage_id.done", "=", False),
            ("stage_id.pan_confirmed", "=", True),
        ]

    @api.model
    def _pan_book_downtime(self, centers):
        """Book what is down at these work centers, as everything is now. A minute counts once: what somebody blocked by
        hand stays as it is, and so does the breakdown that began first."""
        Time = (
            self.env["mrp.workcenter.productivity"]
            .sudo()
            .with_context(pan_downtime=OURS)
        )
        loss = Time._pan_failure()
        for center in centers.sudo().exists():
            requests = self.sudo().search(
                [("pan_workcenter_id", "=", center.id), *self._pan_down_domain()],
                order="schedule_date, id",
            )
            booked = Time.search(
                [
                    ("workcenter_id", "=", center.id),
                    ("pan_maintenance_id", "!=", False),
                ]
            )
            if not loss or not (requests or booked):
                continue
            center._pan_lock()
            by_hand = Time.search(
                [
                    ("workcenter_id", "=", center.id),
                    ("pan_maintenance_id", "=", False),
                    ("loss_type", "in", BLOCKS),
                    "|",
                    ("date_end", "=", False),
                    ("date_end", ">", requests[:1].schedule_date),
                ]
            )
            taken = Intervals(
                (time.date_start, time.date_end or datetime.max, center)
                for time in by_hand
            )
            for request in requests:
                end = request.schedule_end
                if request.pan_done_date and not request.pan_time_over:
                    end = request.pan_done_date
                down = Intervals([(request.schedule_date, end, center)])
                lines = booked.filtered(
                    lambda t, request=request: t.pan_maintenance_id == request
                )
                booked -= lines
                request._pan_book_lines(lines.sorted("date_start"), down - taken, loss)
                taken |= down
            booked.unlink()

    def _pan_book_lines(self, lines, times, loss):
        for line, time in zip_longest(lines, times):
            if not time:
                line.unlink()
                continue
            values = {
                "date_start": time[0],
                "date_end": time[1],
                "description": self.name,
            }
            if not line:
                center = self.pan_workcenter_id
                lines.create(
                    {
                        **values,
                        "workcenter_id": center.id,
                        "company_id": (center.company_id or self.company_id).id,
                        "loss_id": loss.id,
                        "pan_maintenance_id": self.id,
                    }
                )
            elif any(line[name] != value for name, value in values.items()):
                line.write(values)

    @api.model
    def _pan_cron_downtime(self):
        """A breakdown that was planned for later begins without anybody writing on it."""
        started = self.search(
            [*self._pan_down_domain(), ("pan_downtime_ids", "=", False)]
        )
        self._pan_book_downtime(started.pan_workcenter_id)
