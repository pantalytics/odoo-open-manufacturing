# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import models

from ..together import together


class IrModuleModule(models.Model):
    _inherit = "ir.module.module"

    def button_upgrade(self):
        """Upgrade in Apps, on any of our modules: with the others it cannot do without."""
        names = together(self.env.cr, self.mapped("name")) if self else ()
        more = (
            self.search([("name", "in", list(names - set(self.mapped("name"))))])
            if names
            else self
        )
        return super(IrModuleModule, self | more).button_upgrade()
