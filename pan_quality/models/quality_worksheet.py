# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import base64

from odoo import api, fields, models
from odoo.exceptions import ValidationError


class PanQualityPoint(models.Model):
    """The work instruction as a PDF."""

    _inherit = "pan.quality.point"

    worksheet_document = fields.Binary("Worksheet", attachment=True)
    worksheet_document_name = fields.Char("File Name")
    worksheet_document_page = fields.Integer(
        "Open at Page", default=1, help="The page that is shown first."
    )

    _worksheet_page = models.Constraint(
        "CHECK (worksheet_document_page > 0)", "The first page is 1."
    )

    @api.constrains("worksheet_document")
    def _check_worksheet_document(self):
        for point in self.with_context(bin_size=False):
            content = base64.b64decode(point.worksheet_document or b"")
            if content and not content.startswith(b"%PDF-"):
                raise ValidationError(
                    self.env._("%s: the worksheet is not a PDF.", point.title)
                )

    def _worksheet_key(self):
        """Another file is another key. False without a worksheet."""
        self.ensure_one()
        file = (
            self.env["ir.attachment"]
            .sudo()
            .search_fetch(
                [
                    ("res_model", "=", self._name),
                    ("res_field", "=", "worksheet_document"),
                    ("res_id", "=", self.id),
                ],
                ["checksum"],
                limit=1,
            )
        )
        return file.checksum


class PanQualityCheck(models.Model):
    _inherit = "pan.quality.check"

    # Read with the rights on the check: who sees the check sees its worksheet, and no other file.
    worksheet_document = fields.Binary(related="point_id.worksheet_document")
    worksheet_document_page = fields.Integer(related="point_id.worksheet_document_page")
    has_worksheet = fields.Boolean(compute="_compute_has_worksheet")

    @api.depends("point_id.worksheet_document")
    def _compute_has_worksheet(self):
        for check in self:
            check.has_worksheet = any(
                point._worksheet_key() for point in check.sudo().point_id
            )

    def _worksheet(self):
        """Where a screen of our own reads it, and the page to open. False without one."""
        self.ensure_one()
        key = self.sudo().point_id and self.sudo().point_id._worksheet_key()
        if not key:
            return False
        return {
            "url": f"/web/content/{self._name}/{self.id}/worksheet_document?unique={key}",
            "page": self.worksheet_document_page or 1,
        }
