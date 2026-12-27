# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import ast

from odoo import api, fields, models


class PanPlmType(models.Model):
    _name = "pan.plm.type"
    _inherit = ["pan.plm.type", "mail.alias.mixin"]

    alias_id = fields.Many2one(help="A mail to this address makes a change.")

    def _alias_get_creation_values(self):
        values = super()._alias_get_creation_values()
        values["alias_model_id"] = self.env["ir.model"]._get("pan.plm.change").id
        if self.id:
            defaults = ast.literal_eval(self.alias_defaults or "{}")
            values["alias_defaults"] = {**defaults, "type_id": self.id}
        return values


class PanPlmChange(models.Model):
    _inherit = "pan.plm.change"
    _primary_email = "email_from"

    email_from = fields.Char("From", readonly=True, copy=False)
    email_cc = fields.Char(copy=False)

    @api.model
    def message_new(self, msg_dict, custom_values=None):
        """A mail to the address of a type. Which product it is about, and whose it is, an engineer says."""
        values = {
            "name": msg_dict.get("subject") or self.env._("No Subject"),
            "user_id": False,
            **(custom_values or {}),
        }
        return super().message_new(msg_dict, values)
