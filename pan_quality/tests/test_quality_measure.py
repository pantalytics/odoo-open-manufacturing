# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import QualityCommon


@tagged("post_install", "-at_install")
class TestMeasure(QualityCommon):
    """The dialog of a transfer: outside the limits is asked once, without limits somebody says it."""

    def _limited(self, low=10, high=12):
        self._point(test_type="measure", tolerance_min=low, tolerance_max=high)
        picking = self._receipt()
        return picking, self._wizard(picking.button_validate())

    def test_correct(self):
        picking, wizard = self._limited()
        wizard.measure = 15
        wizard.action_pass()
        check = picking.pan_check_ids
        self.assertEqual((wizard.phase, check.state), ("confirm", "none"))
        self.assertEqual(
            wizard.asked,
            "You measured 15 mm and it should be between 10 mm and 12 mm.",
        )
        wizard.action_correct_measure()
        self.assertEqual((wizard.phase, wizard.measure), ("ask", 15))
        wizard.measure = 11
        wizard.action_pass()
        self.assertEqual((check.state, check.measure), ("pass", 11))
        self.assertEqual(len(picking.pan_check_ids), 1)

    def test_confirm(self):
        picking, wizard = self._limited()
        wizard.measure = 15
        with self.assertRaisesRegex(UserError, "enter the measure"):
            wizard.action_confirm_measure()
        wizard.action_pass()
        wizard.action_pass()
        self.assertEqual(wizard.phase, "confirm", "Confirm twice is no yes")
        wizard.action_confirm_measure()
        check = picking.pan_check_ids
        self.assertEqual((wizard.phase, check.state), ("failed", "fail"))
        self.assertEqual(check.measure, 15)

    def test_one_after_the_other(self):
        """Two transfers at once, as a batch does: each measure is asked for itself."""
        self._point(test_type="measure", tolerance_min=10, tolerance_max=12)
        one, two = self._receipt(), self._receipt()
        wizard = self._wizard((one | two).button_validate())
        for picking in (one, two):
            self.assertEqual(wizard.check_id, picking.pan_check_ids)
            wizard.measure = 15
            wizard.action_pass()
            self.assertEqual(wizard.phase, "confirm")
            wizard.action_correct_measure()
            wizard.measure = 11
            wizard.action_pass()
        (one | two).button_validate()
        self.assertEqual((one.state, two.state), ("done", "done"))

    def test_without_limits(self):
        """Zero and zero: the one who measures says it, and a zero that may be nothing is asked."""
        for result, measure in (("pass", 7), ("fail", 7), ("pass", 0), ("fail", 0)):
            picking, wizard = self._limited(0, 0)
            check = picking.pan_check_ids
            self.assertFalse(wizard.limits)
            wizard.measure = measure
            getattr(wizard, f"action_{result}")()
            if not measure:
                self.assertEqual((wizard.phase, check.state), ("confirm", "none"))
                self.assertEqual(wizard.asked, "You measured 0 mm.")
                wizard.action_confirm_measure()
            self.assertEqual((check.state, check.measure), (result, measure))
            self.assertTrue(check.has_measure)
            check.sudo().point_id.active = False

    def test_without_limits_needs_a_judgement(self):
        picking = self._limited(0, 0)[0]
        with self.assertRaisesRegex(UserError, "Pass or Fail"):
            picking.pan_check_ids._answer(measure=5)

    def test_one_side_zero_is_a_limit(self):
        picking = self._limited(0, 5)[0]
        with self.assertRaisesRegex(UserError, "between 0 mm and 5 mm"):
            picking.pan_check_ids._answer("pass", measure=-1)
