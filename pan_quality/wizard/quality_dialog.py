# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, models


class PanQualityDialog(models.AbstractModel):
    """A dialog shows what is behind a record that the screen names. The one who opens it has to be allowed to read
    that record: Odoo does not look at it when a dialog is made over RPC."""

    _name = "pan.quality.dialog"
    _description = "Quality Dialog"

    @api.model_create_multi
    def create(self, vals_list):
        dialogs = super().create(vals_list)
        dialogs._check_named()
        return dialogs

    def write(self, vals):
        result = super().write(vals)
        self._check_named()
        return result

    def _check_named(self):
        for name, field in self._fields.items():
            if field.store and field.type in ("many2one", "many2many"):
                # As superuser: what may not be read would be left out in silence.
                named = self.sudo().with_context(active_test=False).mapped(name)
                if named:
                    named.with_env(self.env).check_access("read")

    def _read(self, checks):
        """These checks as superuser, for who may read them. Before a dialog is saved a field is computed as well."""
        checks.check_access("read")
        return checks.sudo()
