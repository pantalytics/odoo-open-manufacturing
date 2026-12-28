# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import fields, models


class MaintenanceEquipment(models.Model):
    _inherit = "maintenance.equipment"

    pan_workcenter_id = fields.Many2one(
        "mrp.workcenter",
        "Work Center",
        check_company=True,
        index="btree_not_null",
        tracking=True,
    )
