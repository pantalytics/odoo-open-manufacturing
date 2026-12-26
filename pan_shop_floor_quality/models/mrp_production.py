# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import models


class MrpProduction(models.Model):
    _inherit = "mrp.production"

    def _split_productions(self, *args, **kwargs):
        """What is left to do at each work order is known now, and so are its checks."""
        productions = super()._split_productions(*args, **kwargs)
        (productions - self)._pan_sync_checks()
        return productions
