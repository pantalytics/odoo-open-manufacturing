# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models
from odoo.exceptions import UserError


class PanPlmChange(models.Model):
    """Back to an old version is a change like any other: its new version starts as a copy of the old one, and is compared
    with the current one."""

    _inherit = "pan.plm.change"

    source_bom_id = fields.Many2one(
        "mrp.bom",
        "Back To",
        readonly=True,
        copy=False,
        index="btree_not_null",
        ondelete="restrict",
    )

    @api.model
    def _protected_fields(self):
        return super()._protected_fields() | {"source_bom_id"}

    def _version_to_copy(self):
        return self.source_bom_id or self.bom_id

    def _documents_to_copy(self):
        if self.source_bom_id:
            return self.source_bom_id.with_company(self.company_id)._pan_documents()
        return self._current_documents()

    def _match_source(self):
        """Tell which part of the current version each part of the copy is: they come from the same one."""
        Snapshot = self.env["pan.plm.snapshot"].sudo()
        source = self.source_bom_id.sudo()
        known = {
            **Snapshot._take(source),
            "document": self._origins(self.sudo()._documents_to_copy()),
        }
        self._match_parts(self.bom_id, self._current_documents(), known)

    @api.model
    def _origins(self, documents):
        """The files of an old version are copies: the file of the product they were, is what the current one still is."""
        return {str(d.pan_origin_ref or d.id): True for d in documents}


class MrpBom(models.Model):
    _inherit = "mrp.bom"

    pan_is_replaced = fields.Boolean(compute="_compute_pan_is_replaced")

    @api.depends("active", "pan_change_ids.state")
    def _compute_pan_is_replaced(self):
        for bom in self:
            bom.pan_is_replaced = bom._pan_is_replaced()

    def action_pan_restore(self):
        """Start the change that makes this version the current one again."""
        self.ensure_one()
        current = self._pan_now()
        if not self._pan_is_replaced() or not current.active:
            raise UserError(self.env._("%s was not replaced.", self.display_name))
        Change = self.env["pan.plm.change"]
        Change.check_access("create")
        change = Change.create(
            {
                "name": self.env._("Back to version %s", self.pan_version),
                "product_tmpl_id": current.product_tmpl_id.id,
                "bom_id": current.id,
                "company_id": (current.company_id or self.env.company).id,
            }
        )
        change.sudo().source_bom_id = self
        change.action_start()
        return {
            "type": "ir.actions.act_window",
            "res_model": change._name,
            "res_id": change.id,
            "views": [(False, "form")],
        }
