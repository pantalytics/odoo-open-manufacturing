# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from lxml import etree

from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import QualityCommon


@tagged("post_install", "-at_install")
class TestDialogGoesOn(QualityCommon):
    """What the dialogs do between one check and the next, and after the last one."""

    def _failed(self, action):
        self.assertEqual(action["res_model"], "pan.quality.failed.wizard")
        return (
            self.env[action["res_model"]]
            .with_user(self.worker)
            .browse(action["res_id"])
        )

    def _click(self, wizard, button, shown):
        """As the browser does: with the check that was on the screen."""
        return getattr(wizard.with_context(pan_shown=shown), button)()

    def _screen(self, wizard):
        return [wizard.check_id.id, wizard.phase]

    def test_double_click(self):
        """The second click is about the check that is gone: the next one is shown, and not answered."""
        for button in ("action_pass", "action_fail"):
            points = self._point(must_pass=False) | self._point(must_pass=False)
            picking = self._receipt()
            wizard = self._wizard(picking.button_validate())
            first, second = picking.pan_check_ids.sorted("id")
            shown = self._screen(wizard)
            self._click(wizard, button, shown)
            action = self._click(wizard, button, shown)
            self.assertEqual((first.state, second.state), (button[7:], "none"))
            self.assertEqual((action["res_id"], wizard.check_id), (wizard.id, second))
            self._click(wizard, button, self._screen(wizard))
            self.assertEqual(second.state, button[7:])
            points.active = False

    def test_double_click_on_a_measure(self):
        point = {
            "test_type": "measure",
            "tolerance_min": 1,
            "tolerance_max": 2,
            "must_pass": False,
        }
        self._point(**point)
        self._point(**point)
        picking = self._receipt()
        wizard = self._wizard(picking.button_validate())
        first, second = picking.pan_check_ids.sorted("id")
        wizard.measure = 3
        shown = self._screen(wizard)
        self._click(wizard, "action_pass", shown)
        self.assertEqual(wizard.phase, "confirm")
        self._click(wizard, "action_pass", shown)
        self.assertEqual((wizard.phase, first.state), ("confirm", "none"))
        shown = self._screen(wizard)
        self._click(wizard, "action_confirm_measure", shown)
        self._click(wizard, "action_confirm_measure", shown)
        self.assertEqual((first.state, second.state), ("fail", "none"))
        self.assertEqual((wizard.check_id, wizard.phase), (second, "ask"))

    def test_every_button_says_what_is_shown(self):
        view = self.env.ref("pan_quality.view_check_wizard_form")
        buttons = etree.fromstring(view.arch).xpath("//footer/button[@type='object']")
        self.assertEqual(len(buttons), 10)
        for button in buttons:
            self.assertEqual(button.get("context"), "{'pan_shown': [check_id, phase]}")

    def test_alert_and_on(self):
        """An alert is there at once, and the checks after it are asked."""
        self._point()
        self._point(title="Second")
        picking = self._receipt()
        wizard = self._wizard(picking.button_validate())
        first, second = picking.pan_check_ids.sorted("id")
        wizard.action_fail()
        for _click in range(2):
            action = wizard.action_create_alert()
            self.assertEqual(action["res_id"], wizard.id)
        self.assertEqual(len(picking.pan_alert_ids), 1)
        self.assertEqual(wizard.alert_ids, first.alert_ids)
        wizard.action_next()
        self.assertEqual((wizard.check_id, wizard.phase), (second, "ask"))
        self.assertFalse(wizard.alert_ids)

    def test_alert_for_what_has_none(self):
        self._point()
        self._point(title="Second")
        picking = self._receipt()
        checks = picking.pan_check_ids
        checks.action_fail()
        dialog = self._failed(picking.button_validate())

        def alerts():
            # Each click is a new request.
            dialog.invalidate_recordset()
            return dialog.needs_alert, dialog.alert_count

        self.assertEqual(alerts(), (True, 0))
        checks[0]._create_alerts()
        self.assertEqual(alerts(), (True, 1))
        dialog.action_create_alerts()
        self.assertEqual(alerts(), (False, 2))
        self.assertEqual(checks.mapped("alert_count"), [1, 1])

    def _two_products(self):
        self._point()
        self._point(title="Other", product_ids=[(6, 0, self.other.ids)])
        picking = self._receipt([(self.product, 10), (self.other, 5)])
        checks = picking.pan_check_ids.sorted("id")
        return picking, *checks

    def test_all_that_failed(self):
        """Also what failed before the dialog was opened, and not what somebody let through."""
        picking, first, second = self._two_products()
        first.action_fail()
        wizard = self._wizard(picking.button_validate())
        self.assertEqual(wizard.check_ids, second)
        wizard.action_fail()
        dialog = self._failed(wizard.action_next())
        self.assertEqual(dialog.line_ids.check_id, first | second)
        first.with_user(self.manager)._accept("Good enough")
        dialog = self._failed(wizard.action_next())
        self.assertEqual(dialog.line_ids.check_id, second)

    def test_failed_goods_that_left(self):
        """They are on another transfer, with a check there: here they hold nothing back."""
        picking, first, second = self._two_products()
        wizard = self._wizard(picking.button_validate())
        wizard.action_fail()
        gone = picking.move_ids.filtered(lambda m: m.product_id == first.product_id)
        other = picking.copy({"move_ids": []})
        gone.picking_id = other
        self.assertEqual(other.pan_check_ids.state, "none")
        self.assertTrue(first.is_blocking and first.picking_id == picking)
        wizard = self._wizard(picking.button_validate())
        self.assertEqual(wizard.check_id, second)
        action = wizard.action_pass()
        self.assertNotEqual(action.get("res_model"), "pan.quality.failed.wizard")

    def test_the_rest_failed_too(self):
        """A dialog about one check while another one failed: nothing is written before both are in it."""
        picking, first, second = self._two_products()
        (first | second).action_fail()
        dialog = self._failed(first.with_user(self.worker)._open_failed())
        dialog.line_ids.good_qty = 6
        self.assertEqual(self._failed(dialog.action_rest()), dialog)
        self.assertEqual(dialog.line_ids.check_id, first | second)
        self.assertEqual(dialog.line_ids.mapped("good_qty"), [6, 0])
        self.assertEqual(picking.move_ids.mapped("quantity"), [10, 5])
        self.assertEqual(first.good_qty, 0)
        dialog.action_rest()
        self.assertEqual(picking.state, "done")
        done = picking.move_ids.filtered(lambda m: m.state == "done")
        self.assertEqual((done.product_id, done.quantity), (self.product, 6))

    def test_the_rest_has_a_check_to_do(self):
        picking, first, second = self._two_products()
        first.action_fail()
        dialog = self._failed(first.with_user(self.worker)._open_failed())
        dialog.line_ids.good_qty = 6
        wizard = self._wizard(dialog.action_rest())
        self.assertEqual(wizard.check_ids, second)
        self.assertEqual((first.good_qty, picking.move_ids[0].quantity), (0, 10))
        wizard.action_pass()
        dialog.action_rest()
        self.assertEqual(picking.state, "done")

    def test_worksheet_measure(self):
        """A dot and a comma are the decimal sign in every language, as in the measure field."""
        row = self.env["pan.quality.check.wizard.question"].new(
            {"name": "Depth", "answer_type": "measure"}
        )
        self.env["res.lang"]._activate_lang("nl_NL")
        for lang in ("en_US", "nl_NL"):
            row = row.with_context(lang=lang)
            for text, value in (
                ("10,5", 10.5),
                ("10.5", 10.5),
                (" 1 015,25 ", 1015.25),
                ("\u22120,5", -0.5),
                (",5", 0.5),
                ("0", 0),
            ):
                row.answer = text
                self.assertEqual(row._value(), value, (lang, text))
            for text in ("1.015,5", "1,015.5", "1e5", "nan", "ten", "1,2,3", "-"):
                row.answer = text
                with self.assertRaisesRegex(UserError, "^Depth: "):
                    row._value()
