# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models
from odoo.exceptions import UserError

# In the context: this is our own doing. Compared with `is`, so nobody can send it over RPC.
OURS = object()
BLOCKS = ("availability", "quality")
KEPT = {"workcenter_id", "date_start", "date_end", "duration", "loss_id", "loss_type"}


class MrpWorkcenterProductivity(models.Model):
    _inherit = "mrp.workcenter.productivity"

    pan_maintenance_id = fields.Many2one(
        "maintenance.request",
        "Maintenance Request",
        copy=False,
        index="btree_not_null",
        ondelete="cascade",
        readonly=True,
    )

    @api.model
    def default_get(self, fields):
        return super().default_get([f for f in fields if f != "pan_maintenance_id"])

    def _pan_without_request(self, vals):
        """Only we say what a request booked: that goes when the request changes."""
        if self.env.context.get("pan_downtime") is OURS:
            return vals
        return {
            key: value for key, value in vals.items() if key != "pan_maintenance_id"
        }

    @api.model_create_multi
    def create(self, vals_list):
        times = super().create([self._pan_without_request(vals) for vals in vals_list])
        times._pan_book_around(times._pan_blocked_centers())
        return times

    def write(self, vals):
        vals = self._pan_without_request(vals)
        if KEPT & vals.keys():
            self._pan_check_kept()
        centers = self._pan_blocked_centers()
        result = super().write(vals)
        if KEPT & vals.keys():
            self._pan_book_around(centers | self._pan_blocked_centers())
        return result

    def unlink(self):
        self._pan_check_kept()
        centers = self._pan_blocked_centers()
        result = super().unlink()
        self._pan_book_around(centers)
        return result

    def _pan_check_kept(self):
        """The downtime of a breakdown is what its request says."""
        if self.env.context.get("pan_downtime") is OURS:
            return
        request = self.sudo().pan_maintenance_id[:1]
        if request:
            raise UserError(
                self.env._(
                    "This time comes from the maintenance request %s. Change it there.",
                    request.name,
                )
            )

    def _pan_blocked_centers(self):
        """Where somebody blocked the work center, not where people worked and not what a request booked."""
        if self.env.context.get("pan_downtime") is OURS:
            return self.env["mrp.workcenter"]
        return self.sudo().filtered(lambda t: t.loss_type in BLOCKS).workcenter_id

    @api.model
    def _pan_book_around(self, centers):
        if centers:
            self.env["maintenance.request"]._pan_book_downtime(centers)

    @api.model
    def _pan_failure(self):
        """Equipment Failure, or what is there when somebody deleted that."""
        Loss = self.env["mrp.workcenter.productivity.loss"].sudo()
        return self.env.ref(
            "mrp.block_reason1", raise_if_not_found=False
        ) or Loss.search([("loss_type", "=", "availability")], limit=1)


class MrpWorkcenterProductivityLoss(models.Model):
    _inherit = "mrp.workcenter.productivity.loss"

    def _convert_to_duration(self, date_start, date_stop, workcenter=False):
        """Odoo counts downtime in working hours. A breakdown is time off for the planning, and must not be here: it would
        have no minutes, and neither would a block by hand at the same time."""
        if workcenter:
            workcenter = workcenter.with_context(pan_breakdowns_count=True)
        return super()._convert_to_duration(date_start, date_stop, workcenter)
