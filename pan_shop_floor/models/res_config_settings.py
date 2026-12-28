# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    pan_shop_floor_sign_in = fields.Boolean(
        related="company_id.pan_shop_floor_sign_in", readonly=False
    )
