# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.addons.product.controllers.product_document import ProductDocumentController


class PanPlmDocumentController(ProductDocumentController):
    def is_model_valid(self, res_model):
        return res_model == "pan.plm.change" or super().is_model_valid(res_model)
