# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from datetime import timedelta

from pytz import timezone

from odoo import api, fields, models
from odoo.tools import SQL
from odoo.tools.date_utils import localized


class MrpWorkcenter(models.Model):
    _inherit = "mrp.workcenter"

    pan_equipment_ids = fields.One2many(
        "maintenance.equipment", "pan_workcenter_id", "Equipment", check_company=True
    )
    pan_maintenance_ids = fields.One2many(
        "maintenance.request", "pan_workcenter_id", "Maintenance"
    )
    pan_maintenance_open_count = fields.Integer(
        "Open Maintenance", compute="_compute_pan_maintenance_open_count"
    )
    pan_effective_date = fields.Date(
        "Effective Date",
        default=fields.Date.context_today,
        help="The time between failures is counted from this date.",
    )
    pan_expected_mtbf = fields.Integer("Expected Mean Time Between Failure")
    pan_mtbf = fields.Integer(
        "Mean Time Between Failure", compute="_compute_pan_failures"
    )
    pan_mttr = fields.Integer("Mean Time To Repair", compute="_compute_pan_failures")
    pan_latest_failure = fields.Date("Latest Failure", compute="_compute_pan_failures")
    pan_next_failure = fields.Date(
        "Estimated Next Failure", compute="_compute_pan_failures"
    )

    @api.depends("pan_maintenance_ids.stage_id.done", "pan_maintenance_ids.archive")
    def _compute_pan_maintenance_open_count(self):
        for center in self:
            center.pan_maintenance_open_count = len(
                center.pan_maintenance_ids.filtered(
                    lambda r: not r.stage_id.done and not r.archive
                )
            )

    @api.depends(
        "pan_effective_date",
        "pan_maintenance_ids.maintenance_type",
        "pan_maintenance_ids.stage_id.done",
        "pan_maintenance_ids.request_date",
        "pan_maintenance_ids.close_date",
    )
    def _compute_pan_failures(self):
        """As Odoo counts them for equipment, over what broke here: the work center itself or its equipment."""
        for center in self:
            failures = center.pan_maintenance_ids.filtered(
                lambda r: (
                    r.maintenance_type == "corrective"
                    and r.stage_id.done
                    and r.request_date
                )
            )
            days = [
                (r.close_date - r.request_date).days for r in failures if r.close_date
            ]
            latest = max(failures.mapped("request_date"), default=False)
            start = center.pan_effective_date
            between = (latest - start).days / len(failures) if latest and start else 0
            center.pan_mttr = sum(days) / len(failures) if failures else 0
            center.pan_mtbf = max(between, 0)
            center.pan_latest_failure = latest
            center.pan_next_failure = center.pan_mtbf and latest + timedelta(
                days=center.pan_mtbf
            )

    def _pan_lock(self):
        """Written and not only locked: of two at once the second one starts again, and sees what the first one did."""
        self.env.cr.execute(
            SQL(
                "UPDATE mrp_workcenter SET write_date = write_date WHERE id = %s",
                self.id,
            ),
            log_exceptions=False,
        )

    def _get_work_days_data_batch(
        self,
        from_datetime,
        to_datetime,
        compute_leaves=True,
        calendar=None,
        domain=None,
    ):
        if domain is None and self.env.context.get("pan_breakdowns_count"):
            breakdowns = (
                self.env["maintenance.request"]
                .sudo()
                .search(
                    [
                        ("pan_workcenter_id", "in", self.ids),
                        ("maintenance_type", "=", "corrective"),
                        ("pan_leave_id.date_from", "<", to_datetime),
                        ("pan_leave_id.date_to", ">", from_datetime),
                    ]
                )
            )
            domain = [
                ("time_type", "=", "leave"),
                ("id", "not in", breakdowns.pan_leave_id.ids),
            ]
            return {
                center.id: center._pan_work_days(from_datetime, to_datetime, domain)
                for center in self
            }
        return super()._get_work_days_data_batch(
            from_datetime, to_datetime, compute_leaves, calendar, domain
        )

    def _pan_work_days(self, start, end, domain):
        """In the time zone of the working hours, as Odoo plans. The resource has one too, and it can be another."""
        calendar, resource = self.resource_calendar_id, self.resource_id
        intervals = calendar._work_intervals_batch(
            localized(start),
            localized(end),
            resource,
            domain,
            tz=timezone(calendar.tz),
        )
        return calendar._get_attendance_intervals_days_data(intervals[resource.id])

    @api.model
    def action_pan_workcenters(self):
        """From the Maintenance app: the work centers of Manufacturing, or what a mechanic may see of them."""
        return self.env["ir.actions.act_window"]._for_xml_id(
            "mrp.mrp_workcenter_action"
            if self.env.user.has_group("mrp.group_mrp_user")
            else "pan_mrp_maintenance.action_workcenter_mechanic"
        )

    def action_pan_maintenance(self):
        self.ensure_one()
        action = self.env["ir.actions.act_window"]._for_xml_id(
            "maintenance.hr_equipment_request_action"
        )
        return {
            **action,
            "domain": [("pan_workcenter_id", "=", self.id)],
            "context": {
                "search_default_active": True,
                "default_company_id": self.company_id.id,
                "default_pan_workcenter_id": self.id,
            },
        }

    def action_pan_request_maintenance(self):
        self.ensure_one()
        return self.env["maintenance.request"]._pan_new(
            {
                "default_company_id": self.company_id.id,
                "default_pan_workcenter_id": self.id,
            }
        )
