# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import models


class MrpProduction(models.Model):
    _inherit = "mrp.production"

    def _cal_price(self, consumed_moves):
        """The last moment before an order is valued: its times are complete, and it is not closed yet."""
        self.workorder_ids._pan_keep_labour()
        return super()._cal_price(consumed_moves)

    def _action_cancel(self):
        self.workorder_ids._pan_keep_labour()
        return super()._action_cancel()
