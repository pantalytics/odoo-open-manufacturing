# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import models


class MrpProduction(models.Model):
    _inherit = "mrp.production"

    def _pan_move_to(self, bom):
        """The work orders are made again: who was asked to do one still is."""
        asked = [
            (workorder.operation_id, workorder.pan_assigned_employee_ids)
            for workorder in self.workorder_ids
            if workorder.pan_assigned_employee_ids
        ]
        super()._pan_move_to(bom)
        same = self.env["pan.plm.change"]._same
        for operation, employees in asked:
            now = same(self.workorder_ids.operation_id, operation)
            workorder = self.workorder_ids.filtered(
                lambda w, now=now: now and w.operation_id == now
            )
            allowed = workorder.workcenter_id.pan_employee_ids or employees
            workorder.pan_assigned_employee_ids = employees & allowed
