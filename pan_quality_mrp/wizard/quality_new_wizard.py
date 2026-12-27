# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models


class PanQualityNewWizard(models.TransientModel):
    _inherit = "pan.quality.new.wizard"

    production_id = fields.Many2one(
        "mrp.production", "Manufacturing Order", readonly=True
    )
    workorder_id = fields.Many2one("mrp.workorder", "Work Order", readonly=True)

    @api.model
    def _document_fields(self):
        return ["workorder_id", "production_id", *super()._document_fields()]
