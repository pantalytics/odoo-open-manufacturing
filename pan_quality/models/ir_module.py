# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import models

from ..together import together


class IrModuleModule(models.Model):
    _inherit = "ir.module.module"

    def button_upgrade(self):
        """Upgrade in Apps takes along what Quality cannot do without."""
        names = self.mapped("name")
        more = together(self.env.cr, names) - set(names) if names else ()
        modules = self | self.search([("name", "in", list(more))])
        return super(IrModuleModule, modules).button_upgrade()
