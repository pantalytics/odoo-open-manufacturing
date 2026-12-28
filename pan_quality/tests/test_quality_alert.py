# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.tests import Form, tagged

from .common import QualityCommon


@tagged("post_install", "-at_install")
class TestAlert(QualityCommon):
    def test_from_a_check(self):
        self._point()
        picking = self._receipt()
        action = picking.pan_check_ids.action_create_alert()
        form = Form(
            self.env["pan.quality.alert"]
            .with_user(self.worker)
            .with_context(**action["context"])
        )
        alert = form.save()
        self.assertEqual(alert.product_id, self.product)
        self.assertEqual(alert.picking_id, picking)
        self.assertEqual(alert.name[:2], "QA")
        self.assertEqual(picking.pan_alert_count, 1)
        self.assertEqual(picking.pan_check_ids.alert_count, 1)

    def test_stages_and_dates(self):
        alert = (
            self.env["pan.quality.alert"]
            .with_user(self.quality_user)
            .create({"title": "Scratch"})
        )
        self.assertEqual(alert.stage_id, self.env.ref("pan_quality.stage_new"))
        self.assertFalse(alert.date_close)
        alert.stage_id = self.env.ref("pan_quality.stage_solved")
        self.assertTrue(alert.date_close and alert.is_closed)
        alert.stage_id = self.env.ref("pan_quality.stage_cause")
        self.assertFalse(alert.date_close or alert.is_closed)

    def test_lot_by_name(self):
        lot = self.env["stock.lot"].create({"name": "L1", "product_id": self.serial.id})
        alert = self.env["pan.quality.alert"].create(
            {"title": "x", "product_id": self.serial.id, "lot_name": "L1"}
        )
        self.assertEqual(alert.lot_ids, lot)
