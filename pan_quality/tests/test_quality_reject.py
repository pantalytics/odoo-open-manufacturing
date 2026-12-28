# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged

from .common import QualityCommon, png


@tagged("post_install", "-at_install")
class TestReject(QualityCommon):
    """A picture passes when it is taken; somebody of Quality can look at it later."""

    def _taken(self):
        self._point(test_type="picture")
        picking = self._receipt()
        check = picking.pan_check_ids
        self.assertEqual(check.with_user(self.worker)._answer(picture=png()), "pass")
        return picking, check

    def _reject(self, check, user=None, reason="Not sharp"):
        wizard = self.env["pan.quality.reject.wizard"].with_user(
            user or self.quality_user
        )
        return wizard.create({"check_id": check.id, "reason": reason}).action_reject()

    def test_before_validate(self):
        picking, check = self._taken()
        action = self._reject(check)
        self.assertEqual((check.state, check.user_id), ("fail", self.worker))
        self.assertTrue(check.picture)
        message = check.message_ids.filtered(lambda m: "Not sharp" in (m.body or ""))
        self.assertEqual(message.author_id, self.quality_user.partner_id)
        wizard = self._wizard(action, self.quality_user)
        self.assertEqual((wizard.phase, wizard.check_id), ("failed", check))
        blocked = picking.button_validate()
        self.assertEqual(blocked["res_model"], "pan.quality.failed.wizard")
        self.assertNotEqual(picking.state, "done")

    def test_after_validate(self):
        """The goods are where they are: only an alert is left to make."""
        picking, check = self._taken()
        picking.button_validate()
        self.assertEqual(picking.state, "done")
        moves = self.env["stock.move"].search_count([])
        action = self._reject(check)
        self.assertEqual((check.state, picking.pan_check_state), ("fail", "fail"))
        self.assertEqual(self.env["stock.move"].search_count([]), moves)
        self.assertEqual(picking.state, "done")
        self.assertEqual(action["res_model"], "pan.quality.failed.wizard")
        wizard = self.env["pan.quality.failed.wizard"].browse(action["res_id"])
        wizard = wizard.with_user(self.quality_user)
        self.assertFalse(wizard.is_open or wizard.has_rest)
        wizard.action_create_alerts()
        self.assertEqual(check.alert_ids.picking_id, picking)

    def test_refused(self):
        _picking, check = self._taken()
        with self.assertRaises(AccessError):
            self._reject(check, self.worker)
        with self.assertRaises(AccessError):
            check.with_user(self.worker)._reject_picture("x")
        with self.assertRaisesRegex(UserError, "Give a reason"):
            self._reject(check, reason=" ")
        with self.assertRaises(UserError):
            check.with_user(self.quality_user).state = "fail"
        self.assertEqual(check.state, "pass")
        self._reject(check)
        with self.assertRaisesRegex(UserError, "no picture to reject"):
            self._reject(check)
        look = self.env["pan.quality.check"].create({"title": "x", "state": "pass"})
        with self.assertRaisesRegex(UserError, "no picture to reject"):
            self._reject(look)

    def test_checked_again(self):
        _picking, check = self._taken()
        check.with_user(self.worker).action_check_again()
        with self.assertRaisesRegex(UserError, "no picture to reject"):
            self._reject(check)

    def test_other_company(self):
        company = self.env["res.company"].create({"name": "Other"})
        secret = self.env["pan.quality.check"].create(
            {
                "title": "Secret",
                "company_id": company.id,
                "test_type": "picture",
                "state": "pass",
            }
        )
        with self.assertRaises(AccessError):
            self._reject(secret)
