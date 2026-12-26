# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models


class PanQualityCheck(models.Model):
    _inherit = "pan.quality.check"

    employee_id = fields.Many2one(
        "hr.employee",
        "Operator",
        copy=False,
        index="btree_not_null",
        ondelete="restrict",
    )

    @api.model
    def _protected_fields(self):
        return super()._protected_fields() | {"employee_id"}

    def _answered_by(self):
        return self.employee_id.name or super()._answered_by()
