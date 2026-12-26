# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import fields, models


class ProductTemplate(models.Model):
    _inherit = "product.template"

    pan_version = fields.Integer("Version", default=1, copy=False, readonly=True)
    pan_change_ids = fields.One2many(
        "pan.plm.change", "product_tmpl_id", "Engineering Changes", copy=False
    )
    pan_change_count = fields.Integer(
        "Engineering Changes Count", compute="_compute_pan_change_count"
    )

    def _compute_pan_change_count(self):
        counts = dict(
            self.env["pan.plm.change"]._read_group(
                [("product_tmpl_id", "in", self.ids)], ["product_tmpl_id"], ["__count"]
            )
        )
        for product in self:
            product.pan_change_count = counts.get(product, 0)

    def action_pan_changes(self):
        self.ensure_one()
        action = self.env["ir.actions.act_window"]._for_xml_id("pan_plm.action_change")
        return dict(
            action,
            domain=[("product_tmpl_id", "=", self.id)],
            context={"default_product_tmpl_id": self.id},
        )


class ProductProduct(models.Model):
    _inherit = "product.product"

    def action_pan_changes(self):
        return self.product_tmpl_id.action_pan_changes()
