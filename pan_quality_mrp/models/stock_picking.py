# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import models


class StockPicking(models.Model):
    _inherit = "stock.picking"

    def _pan_other_checks(self, moves):
        """What a subcontractor made is closed by its receipt: the checks of that order are asked there. Nobody sees
        the order itself."""
        orders = moves.move_orig_ids.production_id.filtered(
            lambda p: (
                p.picking_type_id != self.picking_type_id
                and p.state not in ("done", "cancel")
                and p.sudo().bom_id.type == "subcontract"
            )
        )
        if not orders:
            return super()._pan_other_checks(moves)
        orders._pan_sync_checks()
        return super()._pan_other_checks(moves) | orders.sudo().pan_check_ids
