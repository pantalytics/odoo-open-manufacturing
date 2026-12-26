# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import models


class StockMove(models.Model):
    _inherit = "stock.move"

    def _pan_by_document(self):
        """What an order produces waits for the checks of the order."""
        orders = [
            (production, self.filtered(lambda m, p=production: m.production_id == p))
            for production in self.production_id
        ]
        return super()._pan_by_document() + orders
