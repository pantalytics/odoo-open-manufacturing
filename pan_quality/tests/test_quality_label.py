# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import json

from odoo.exceptions import AccessError, UserError
from odoo.tests import new_test_user, tagged

from .common import QualityCommon


class LabelCommon(QualityCommon):
    def _printed(self, action, user=None):
        """What the report of this action prints, asked as the browser does."""
        self.assertEqual(action["type"], "ir.actions.report")
        self.assertNotIn("close_on_report_download", action, "the dialog goes on")
        action = json.loads(json.dumps(action, default=str))
        report = self.env["ir.actions.report"].with_user(user or self.worker)
        kind = "text" if action["report_type"] == "qweb-text" else "html"
        docids = action["context"].get("active_ids")
        content, _kind = getattr(report, f"_render_qweb_{kind}")(
            action["report_name"], docids, data=action["data"]
        )
        return content.decode() if isinstance(content, bytes) else str(content)


@tagged("post_install", "-at_install")
class TestLabel(LabelCommon):
    def test_passed_when_printed(self):
        self.product.barcode = "BOLT-1"
        self._point(test_type="print_label", test_report_type="zpl")
        picking = self._receipt([(self.product, 3)])
        check = picking.pan_check_ids
        for answer in (check.action_pass, check.action_fail):
            with self.assertRaisesRegex(UserError, "print the label first"):
                answer()
        with self.assertRaisesRegex(UserError, "only answered"):
            check.with_user(self.manager).label_made = True
        wizard = self._wizard(picking.button_validate())
        action = wizard.action_print()
        self.assertEqual(action["tag"], "pan_quality_print_label")
        self.assertEqual(check.state, "none", "the browser did not print it yet")
        text = self._printed(action["params"]["report"])
        self.assertEqual(text.count("^XA"), 3)
        self.assertIn("BOLT-1", text)
        wizard.action_pass()
        self.assertEqual(check.state, "pass")
        picking.button_validate()
        self.assertEqual(picking.state, "done")
        again = self._printed(check.action_print_label())
        self.assertEqual(again.count("^XA"), 3, "again, also when it is done")

    def test_pdf_in_the_layout_of_the_operation(self):
        self.product.barcode = "BOLT-1"
        self._point(test_type="print_label")
        check = self._receipt().pan_check_ids
        name = check.action_print_label()["report_name"]
        self.assertEqual(name, "product.report_producttemplatelabel2x7")
        self.receipts.product_label_format = "4x12"
        action = check.action_print_label()
        self.assertEqual(
            action["report_name"], "product.report_producttemplatelabel4x12noprice"
        )
        self.assertIn("Bolt", self._printed(action))
        self.receipts.product_label_format = "zpl"  # the control point says PDF
        self.assertEqual(check.action_print_label()["report_name"], name)

    def test_lots(self):
        """A lot that is only a name yet, a lot that is there, and none."""
        self._point(
            test_type="print_label", test_report_type="zpl", product_ids=self.serial.ids
        )
        picking = self._receipt([(self.serial, 5)])
        check = picking.pan_check_ids
        with self.assertRaisesRegex(UserError, "enter the lot"):
            check.action_print_label()
        self.assertFalse(check.label_made)
        picking.move_line_ids.lot_name = "LOT-7"
        text = self._printed(check.action_print_label())
        self.assertIn("LOT-7", text)
        self.assertEqual(text.count("^XA"), 5)
        lot = self.env["stock.lot"].create(
            {"name": "LOT-8", "product_id": self.serial.id}
        )
        picking.move_line_ids.write({"lot_id": lot.id, "lot_name": False})
        text = self._printed(check.action_print_label())
        self.assertIn("LOT-8", text)
        self.assertEqual(text.count("^XA"), 1, "one per lot")
        self.receipts.lot_label_format = "zpl_units"
        text = self._printed(check.action_print_label())
        self.assertEqual(text.count("^XA"), 5, "one per unit")

    def test_by_the_kilo_is_one_label(self):
        kilo = self.env.ref("uom.product_uom_kgm")
        sand = self.env["product.product"].create(
            {"name": "Sand", "is_storable": True, "uom_id": kilo.id}
        )
        self._point(
            test_type="print_label", test_report_type="zpl", product_ids=sand.ids
        )
        check = self._receipt([(sand, 750)]).pan_check_ids
        self.assertEqual(self._printed(check.action_print_label()).count("^XA"), 1)

    def test_who_may_not_see_the_check(self):
        self._point(test_type="print_label")
        check = self._receipt().pan_check_ids
        nobody = new_test_user(self.env, "q_nobody", "base.group_user")
        with self.assertRaises(AccessError):
            check.with_user(nobody).action_print_label()
        look = self._point(title="Look")
        other = self._receipt().pan_check_ids.filtered(lambda c: c.point_id == look)
        with self.assertRaisesRegex(UserError, "prints no label"):
            other.action_print_label()
