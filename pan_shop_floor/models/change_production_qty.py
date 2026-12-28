# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import models
from odoo.exceptions import UserError


class ChangeProductionQty(models.TransientModel):
    _inherit = "change.production.qty"

    def change_prod_qty(self):
        """The office changes an order that is worked on. What code of Odoo changes by itself goes as Odoo does it."""
        floor = self.env["pan.shop.floor"]
        if not self.env.context.get("skip_activity"):
            for production in self.mo_id:
                if production.state in ("done", "cancel"):
                    # Closed on a tablet while this was open: Odoo would change what is in stock, not what was used.
                    raise UserError(
                        self.env._("%s is closed already.", production.name)
                    )
        booked = {
            workorder: floor._booked_by_done(workorder)
            for workorder in self.mo_id.workorder_ids
            if workorder.state == "done" and floor._done_taps(workorder)
        }
        result = super().change_prod_qty()
        for workorder, moves in booked.items():
            if workorder.state != "done":
                # There is more to make: the next Done says how much was used.
                moves.picked = False
        return result
