# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import fields, models


class MaintenanceStage(models.Model):
    _inherit = "maintenance.stage"

    pan_confirmed = fields.Boolean(
        "Request Confirmed",
        help="Requests in this stage block their work center when Block Work Center is on.",
    )

    def write(self, vals):
        result = super().write(vals)
        if {"pan_confirmed", "done"} & vals.keys():
            requests = (
                self.env["maintenance.request"]
                .sudo()
                .search(
                    [
                        ("stage_id", "in", self.ids),
                        ("pan_block_workcenter", "=", True),
                        ("archive", "=", False),
                    ]
                )
            )
            if "done" in vals:
                requests._pan_note_done()
            requests._pan_plan_time_off()
            requests._pan_book_downtime(requests.pan_workcenter_id)
        return result

    def _pan_confirm_open(self):
        """For a new installation: the stage a request arrives in is not confirmed, the open ones after it are."""
        stages = self.search([("done", "=", False)])
        (stages[1:] or stages).pan_confirmed = True
