# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, models


class MrpMultiLevel(models.TransientModel):
    _inherit = "mrp.multi.level"

    @api.model
    def _prepare_mrp_move_data_bom_explosion(
        self, product, bomline, qty, *args, **kwargs
    ):
        """The demand for a component is in the unit of the component. The OCA leaves it in that of the line: 250 g of
        something kept in kg became 250 kg. Worked out here from the line, so that it stays right when they convert too."""
        values = super()._prepare_mrp_move_data_bom_explosion(
            product, bomline, qty, *args, **kwargs
        )
        bom = bomline.bom_id
        made = product.product_id.uom_id._compute_quantity(
            qty, bom.product_uom_id, round=False
        )
        values["mrp_qty"] = -bomline.product_uom_id._compute_quantity(
            made / bom.product_qty * bomline.product_qty,
            bomline.product_id.uom_id,
            rounding_method="HALF-UP",
        )
        return values
