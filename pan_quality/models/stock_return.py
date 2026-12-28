# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, models
from odoo.exceptions import UserError


class StockReturnPicking(models.TransientModel):
    _inherit = "stock.return.picking"

    @api.depends("picking_id")
    def _compute_moves_locations(self):
        """What failed on a delivery was never delivered. What failed on a receipt did come in, and can go back."""
        res = super()._compute_moves_locations()
        for wizard in self:
            wizard.product_return_moves = wizard.product_return_moves.filtered(
                lambda line: not line.move_id._pan_went_nowhere()
            )
        return res

    def _create_return(self):
        if self.picking_id and not self.product_return_moves:
            raise UserError(
                self.env._(
                    "%s: there is nothing to return.", self.picking_id.display_name
                )
            )
        return super()._create_return()
