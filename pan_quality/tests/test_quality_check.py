# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import base64

from odoo.addons.pan_quality.models.quality_check_answer import OutsideLimits
from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged

from .common import QualityCommon, png


@tagged("post_install", "-at_install")
class TestCheck(QualityCommon):
    def _check(self, **vals):
        self._point(**vals)
        return self._receipt().pan_check_ids

    def test_pass_and_who(self):
        check = self._check()
        self.assertEqual(check.state, "none")
        check.action_pass()
        self.assertEqual(check.state, "pass")
        self.assertEqual(check.user_id, self.worker)
        self.assertTrue(check.control_date)

    def test_result_is_not_a_field_to_write(self):
        """Not over RPC either, by nobody but the server."""
        check = self._check()
        for user in (self.worker, self.quality_user, self.manager):
            for vals in (
                {"state": "pass"},
                {"must_pass": False},
                {"picking_id": False},
                {"accepted_by_id": user.id},
                {"failure_location_id": self.stock.id},
                {"tolerance_max": 99},
            ):
                with self.assertRaises(UserError):
                    check.with_user(user).write(vals)
        with self.assertRaises(UserError):
            check.with_user(self.manager).unlink()
        with self.assertRaises(UserError):
            check.with_user(self.manager).create({"title": "x", "state": "pass"})
        self.assertEqual(check.state, "none")

    def test_result_is_not_a_default(self):
        """Something in the context is not a way around it, also not where the server makes the check."""
        point = self._point(test_type="measure", tolerance_min=9, tolerance_max=11)
        company = self.env["res.company"].create({"name": "Other"})
        defaults = {
            "default_state": "pass",
            "default_is_manual": False,
            "default_name": "x",
            "default_answers": [{"name": "x", "value": "pass", "state": "pass"}],
            "default_accepted_by_id": self.manager.id,
            "default_good_qty": 10,
            "default_measure": 10,
            "default_has_measure": True,
            "default_failure_location_id": self.stock.id,
        }
        quality = self.env["pan.quality.check"].with_user(self.quality_user)
        check = quality.with_context(
            **defaults, default_point_id=point.id, default_tolerance_max=99
        ).create({"title": "x"})
        self.assertEqual((check.state, check.is_manual), ("none", True))
        self.assertEqual((check.point_id, check.tolerance_max), (point, 11))
        self.assertNotEqual(check.name, "x")
        self.assertFalse(check.answers or check.accepted_by_id or check.good_qty)
        self.assertFalse(check.failure_location_id or check.has_measure)
        with self.assertRaises(AccessError):
            quality.with_context(default_company_id=company.id).create({"title": "x"})
        with self.assertRaises(AccessError):
            quality.with_user(self.worker).with_context(**defaults).create(
                {"title": "x"}
            )
        picking = self._receipt(confirm=False).with_context(
            **defaults,
            default_must_pass=False,
            default_replaced_by_id=check.id,
            default_company_id=company.id,
        )
        picking.action_confirm()
        made = picking.sudo().pan_check_ids
        self.assertEqual((made.state, made.must_pass), ("none", True))
        self.assertTrue(made.is_blocking)
        self.assertFalse(made.accepted_by_id or made.replaced_by_id or made.is_manual)
        made.with_user(self.worker).action_fail()
        again = made.with_user(self.worker).with_context(**defaults)
        self.assertEqual(again.action_check_again().state, "none")

    def test_rights_are_not_a_default(self):
        """Alerts and control points: another company, and what somebody may not make."""
        company = self.env["res.company"].create({"name": "Other"})
        for user, model, vals in (
            (self.worker, "pan.quality.alert", {"title": "x"}),
            (self.quality_user, "pan.quality.alert", {"title": "x"}),
            (
                self.manager,
                "pan.quality.point",
                {"title": "x", "picking_type_ids": [(4, self.receipts.id)]},
            ),
        ):
            records = self.env[model].with_user(user)
            with self.assertRaises((AccessError, UserError)):
                records.with_context(default_company_id=company.id).create(vals)
        for user in (self.worker, self.quality_user):
            with self.assertRaises(AccessError):
                self.env["pan.quality.point"].with_user(user).with_context(
                    default_title="x"
                ).create({"picking_type_ids": [(4, self.receipts.id)]})

    def test_not_answered_twice(self):
        check = self._check()
        check.action_fail()
        with self.assertRaisesRegex(UserError, "answered already"):
            check.with_user(self.manager).action_pass()
        self.assertEqual(check.state, "fail")

    def test_no_result_given(self):
        with self.assertRaisesRegex(UserError, "Pass or Fail"):
            self._check()._answer()

    def test_measure_is_judged_by_the_server(self):
        self._point(test_type="measure", norm=10, tolerance_min=9.9, tolerance_max=10.1)
        for value, state in (
            (9.9, "pass"),
            (10.1, "pass"),
            (10.1000004, "pass"),
            (10.10001, "fail"),
            (9.89, "fail"),
            (-10, "fail"),
        ):
            check = self._receipt().pan_check_ids
            if state == "fail":
                with self.assertRaises(OutsideLimits):
                    check._answer("pass", measure=value)
                self.assertEqual((check.state, check.has_measure), ("none", False))
            check._answer("pass", measure=value, confirmed=True)
            self.assertEqual(check.state, state, value)
        check = self._receipt().pan_check_ids
        for value in (None, "10", True, float("nan"), float("inf")):
            with self.assertRaisesRegex(UserError, "enter the measure"):
                check._answer("pass", measure=value)
        self.assertEqual(check.state, "none")

    def test_picture(self):
        check = self._check(test_type="picture")
        with self.assertRaisesRegex(UserError, "take a picture"):
            check.action_pass()
        svg = base64.b64encode(b'<svg xmlns="http://www.w3.org/2000/svg"/>')
        with self.assertRaisesRegex(UserError, "not a picture"):
            check._answer("pass", picture=svg)
        check._answer("pass", picture=png())
        self.assertEqual(check.state, "pass")
        self.assertTrue(check.picture)

    def test_check_again_keeps_the_first(self):
        check = self._check()
        check.action_fail()
        again = check.action_check_again()
        self.assertEqual((check.state, again.state), ("fail", "none"))
        self.assertEqual(check.replaced_by_id, again)
        self.assertFalse(again.user_id)
        with self.assertRaisesRegex(UserError, "checked again"):
            check.action_check_again()
        again.action_pass()
        self.assertEqual(again.picking_id.pan_check_state, "pass")

    def test_accept_is_for_the_manager(self):
        check = self._check()
        check.action_fail()
        for user in (self.worker, self.quality_user):
            with self.assertRaises(AccessError):
                check.with_user(user)._accept("fine")
        with self.assertRaises(AccessError):
            self.env["pan.quality.accept.wizard"].with_user(self.quality_user).create(
                {"check_id": check.id, "reason": "fine"}
            )
        self.assertTrue(check.is_blocking)
        self.env["pan.quality.accept.wizard"].with_user(self.manager).create(
            {"check_id": check.id, "reason": "Customer agrees"}
        ).action_accept()
        self.assertFalse(check.is_blocking)
        self.assertEqual(check.state, "fail", "it stays failed")
        self.assertEqual(check.accepted_by_id, self.manager)

    def test_by_hand(self):
        check = (
            self.env["pan.quality.check"]
            .with_user(self.quality_user)
            .create({"title": "Loose", "product_id": self.product.id})
        )
        self.assertTrue(check.is_manual)
        check.action_pass()
        self.assertEqual(check.user_id, self.quality_user)
        with self.assertRaises(AccessError):
            check.with_user(self.worker).create({"title": "x"})

    def test_other_company(self):
        company = self.env["res.company"].create({"name": "Other"})
        check = (
            self.env["pan.quality.check"]
            .sudo()
            .create({"title": "x", "company_id": company.id})
        )
        with self.assertRaises(AccessError):
            check.with_user(self.quality_user).action_pass()

    def test_sample(self):
        self._point(sample_percentage=25)
        self.assertIn("3 of 10", self._receipt().pan_check_ids.sample)

    def test_made_by_hand_does_not_answer_the_control_point(self):
        """A check beside the real one, with other limits, by a call: it is another question."""
        point = self._point(test_type="measure", tolerance_min=9, tolerance_max=11)
        picking = self._receipt()
        real = picking.pan_check_ids
        by_hand = (
            self.env["pan.quality.check"]
            .with_user(self.quality_user)
            .create(
                {
                    "title": "Easy",
                    "point_id": point.id,
                    "picking_id": picking.id,
                    "product_id": self.product.id,
                    "test_type": "pass_fail",
                    "must_pass": False,
                    "tolerance_max": 999,
                }
            )
        )
        self.assertEqual(
            (by_hand.test_type, by_hand.must_pass, by_hand.tolerance_max),
            ("measure", True, 11),
        )
        by_hand._answer(measure=10)
        real.sudo().unlink()
        picking._pan_sync_checks()
        again = picking.pan_check_ids - by_hand
        self.assertEqual((len(again), again.state), (1, "none"))

    def test_limits_as_people_write_them(self):
        self._point(test_type="measure", tolerance_min=10.15, tolerance_max=1015)
        check = self._receipt().pan_check_ids
        self.assertEqual(check._limits_text(), "10.15 to 1015 mm")
        self.env["res.lang"]._activate_lang("nl_NL")
        self.env["res.lang"].search([("code", "=", "nl_NL")]).write(
            {"decimal_point": ",", "thousands_sep": "."}
        )
        text = check.with_context(lang="nl_NL")._limits_text()
        self.assertIn("10,15", text)
        self.assertIn("1015", text)
