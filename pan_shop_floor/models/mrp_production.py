# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import models


class MrpProduction(models.Model):
    _inherit = "mrp.production"

    def copy(self, default=None):
        """A backorder is the rest of the same work and keeps its people; a duplicate is new work."""
        copies = super().copy(default)
        copies.workorder_ids.pan_assigned_employee_ids = False
        return copies
