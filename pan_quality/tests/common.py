# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import base64
import io

from PIL import Image
from reportlab.pdfgen.canvas import Canvas

from odoo.tests import TransactionCase, new_test_user


def png(color="red"):
    out = io.BytesIO()
    Image.new("RGB", (8, 8), color).save(out, "PNG")
    return base64.b64encode(out.getvalue())


def pdf(*pages):
    """A PDF with one line of text on each page."""
    out = io.BytesIO()
    paper = Canvas(out)
    for text in pages or ("Worksheet",):
        paper.drawString(100, 700, text)
        paper.showPage()
    paper.save()
    return base64.b64encode(out.getvalue())


class QualityCommon(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(
            context=dict(cls.env.context, tracking_disable=True, lang="en_US")
        )
        cls.company = cls.env.company
        cls.warehouse = cls.env["stock.warehouse"].search(
            [("company_id", "=", cls.company.id)], limit=1
        )
        cls.receipts = cls.warehouse.in_type_id
        cls.stock = cls.warehouse.lot_stock_id
        cls.supplier = cls.env.ref("stock.stock_location_suppliers")
        cls.worker = new_test_user(
            cls.env, "q_worker", "stock.group_stock_user", tz="UTC"
        )
        cls.quality_user = new_test_user(
            cls.env, "q_user", "pan_quality.group_user", tz="UTC"
        )
        cls.manager = new_test_user(
            cls.env, "q_manager", "pan_quality.group_manager", tz="UTC"
        )
        cls.product = cls.env["product.product"].create(
            {"name": "Bolt", "is_storable": True}
        )
        cls.other = cls.env["product.product"].create(
            {"name": "Nut", "is_storable": True}
        )
        cls.serial = cls.env["product.product"].create(
            {"name": "Pump", "is_storable": True, "tracking": "lot"}
        )

    @classmethod
    def _point(cls, **vals):
        return cls.env["pan.quality.point"].create(
            {
                "title": "Look",
                "picking_type_ids": [(6, 0, cls.receipts.ids)],
                "product_ids": [(6, 0, cls.product.ids)],
                **vals,
            }
        )

    @classmethod
    def _template(cls, questions=None, **vals):
        questions = questions or [(0, 0, {"name": "Clean"})]
        return cls.env["pan.quality.template"].create(
            {"name": "Inspection", "question_ids": questions, **vals}
        )

    @classmethod
    def _receipt(cls, lines=None, user=None, confirm=True):
        lines = lines or [(cls.product, 10)]
        picking = cls.env["stock.picking"].create(
            {
                "picking_type_id": cls.receipts.id,
                "location_id": cls.supplier.id,
                "location_dest_id": cls.stock.id,
                "move_ids": [
                    (
                        0,
                        0,
                        {
                            "product_id": product.id,
                            "product_uom_qty": quantity,
                            "location_id": cls.supplier.id,
                            "location_dest_id": cls.stock.id,
                        },
                    )
                    for product, quantity in lines
                ],
            }
        )
        if confirm:
            picking.action_confirm()
        return picking.with_user(user or cls.worker)

    def _wizard(self, action, user=None):
        self.assertEqual(action["res_model"], "pan.quality.check.wizard")
        model = self.env["pan.quality.check.wizard"].with_user(user or self.worker)
        if action.get("res_id"):
            return model.browse(action["res_id"])
        return model.with_context(**action["context"]).create({})
