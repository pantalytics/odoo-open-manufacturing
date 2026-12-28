# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models
from odoo.exceptions import AccessError

from .plm_document import BOM, CLOSED


class IrAttachment(models.Model):
    """Attach Files on a bill of materials adds a design file. What comes with a message is a part of that message."""

    _inherit = "ir.attachment"

    def _post_add_create(self, **kwargs):
        """Odoo makes such a file one of the product, and so of every other bill of materials of it. Here it is one of
        this bill of materials, or of the change that a new version waits for."""
        if self.res_model != BOM:
            return super()._post_add_create(**kwargs)
        bom = self.env[BOM].browse(self.res_id)
        try:
            home = bom.sudo(False)._pan_file_home()
        except AccessError:
            # The upload answers this error without a rollback.
            self.sudo().unlink()
            raise
        self.sudo().write({"res_model": False, "res_id": False})
        result = super()._post_add_create(**kwargs)
        self.sudo().write({"res_model": home._name, "res_id": home.id})
        self.env["product.document"].sudo().create(
            {"ir_attachment_id": self.id, "attached_on_mrp": "bom"}
        )
        self.register_as_main_attachment(force=False)
        return result


class ProductDocument(models.Model):
    _inherit = "product.document"

    @api.model
    def _pan_adopt(self):
        """Files that were attached to a bill of materials before this module: older versions of Odoo left them there.
        Not those of a message, nor the pictures in its text."""
        self.env.flush_all()
        self.env.cr.execute(
            """
            SELECT a.id FROM ir_attachment a JOIN mrp_bom b ON b.id = a.res_id
            WHERE a.res_model = 'mrp.bom' AND a.res_field IS NULL
            AND NOT EXISTS (SELECT FROM product_document d WHERE d.ir_attachment_id = a.id)
            AND NOT EXISTS (SELECT FROM message_attachment_rel m WHERE m.attachment_id = a.id)
            AND NOT EXISTS (
                SELECT FROM mail_message m WHERE m.model = 'mrp.bom' AND m.res_id = b.id
                AND m.body ~ ('/web/(image|content)/' || a.id || '([^0-9]|$)')
            )
            ORDER BY a.id
            """
        )
        documents = self.sudo().browse()
        for (attachment_id,) in self.env.cr.fetchall():
            attachment = self.env["ir.attachment"].sudo().browse(attachment_id)
            bom = self.env[BOM].sudo().browse(attachment.res_id)
            if bom._pan_waits():
                continue
            attachment.company_id = attachment.company_id or bom.company_id
            documents |= documents.create(
                {"ir_attachment_id": attachment.id, "attached_on_mrp": "bom"}
            )
        return documents


class MrpBom(models.Model):
    _inherit = "mrp.bom"

    pan_document_count = fields.Integer(
        "Documents", compute="_compute_pan_document_count"
    )

    @api.depends_context("company")
    def _compute_pan_document_count(self):
        for bom in self:
            bom.pan_document_count = len(bom._pan_documents())

    def _pan_is_replaced(self):
        self.ensure_one()
        bom = self.sudo()
        return not bom.active and any(c.state == "done" for c in bom.pan_change_ids)

    def _pan_waits(self):
        """Never used, or not yet: its files are still with its change."""
        self.ensure_one()
        change = self.sudo().pan_change_id
        return change.new_bom_id == self and change.state != "done"

    def _pan_file_home(self):
        """What a file that is attached here belongs to, for who may write that."""
        self.ensure_one()
        self.check_access("write")
        if self._pan_is_replaced():
            raise AccessError(self.env._("The files of an old version stay."))
        if not self._pan_waits():
            return self
        change = self.sudo().pan_change_id
        if change.state != "progress":
            raise AccessError(self.env._("%s is not in progress.", change.display_name))
        return change

    def _pan_documents(self):
        """The design files of this version: of the change that makes it, of the product and of itself, or as they were
        when it was replaced. Of a bill of materials for all companies: those the company of the user sees."""
        self.ensure_one()
        bom = self.sudo()
        Document = self.env["product.document"].sudo()
        company = bom.company_id or self.env.company
        if bom._pan_waits():
            return bom.pan_change_id._own_documents()
        if bom._pan_is_replaced():
            product = variants = self.env["product.template"]
            return Document._pan_current(product, variants, bom, company)
        return Document._pan_current(bom.product_tmpl_id, bom.product_id, bom, company)

    def _get_extra_attachments(self):
        """Odoo shows the files of the product with every version."""
        ours = self.filtered(lambda b: b._pan_waits() or b._pan_is_replaced())
        result = super(MrpBom, self - ours)._get_extra_attachments()
        for bom in ours:
            result |= bom._pan_documents().ir_attachment_id.sudo(self.env.su)
        return result

    def action_pan_plm_documents(self):
        self.ensure_one()
        if self._pan_waits():
            return self.pan_change_id.action_documents()
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Documents"),
            "res_model": "product.document",
            "view_mode": "kanban,list,form",
            "domain": [("id", "in", self._pan_documents().ids)],
            "context": CLOSED,
        }


class MrpProduction(models.Model):
    _inherit = "mrp.production"

    pan_document_count = fields.Integer(related="bom_id.pan_document_count")

    def action_pan_plm_documents(self):
        """The files of the version this order was made with."""
        self.ensure_one()
        return self.bom_id.action_pan_plm_documents()
