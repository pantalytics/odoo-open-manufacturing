# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged

from .common import QualityCommon


@tagged("post_install", "-at_install")
class TestTemplate(QualityCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.template = cls._template()
        cls.question = cls.template.question_ids
        cls.points = cls._point(test_type="worksheet", template_id=cls.template.id)
        cls.points |= cls._point(
            test_type="worksheet",
            template_id=cls.template.id,
            product_ids=[(6, 0, cls.other.ids)],
        )

    def _by_hand(self, user=None, **vals):
        model = self.env["pan.quality.check"].with_user(user or self.quality_user)
        return model.create({"title": "x", "test_type": "worksheet", **vals})

    def test_shared(self):
        """What changes on the template is asked at every control point, and by every open check."""
        checks = self._receipt([(self.product, 1), (self.other, 1)]).pan_check_ids
        self.assertEqual(checks.point_id, self.points)
        self.assertEqual(checks.template_id, self.template)
        by_hand = self._by_hand(template_id=self.template.id)
        self.template.write(
            {"question_ids": [(5, 0, 0), (0, 0, {"name": "a"}), (0, 0, {"name": "b"})]}
        )
        for asked in (*self.points, *checks, by_hand):
            self.assertEqual([q["name"] for q in asked.questions], ["a", "b"])

    def test_another_template(self):
        check = self._receipt().pan_check_ids
        other = self._template([(0, 0, {"name": "Dry"})])
        self.points[0].template_id = other
        self.assertEqual(check.questions[0]["name"], "Dry")
        self.assertEqual(self.points[1].questions[0]["name"], "Clean")
        check._answer(answers=[{"name": "Dry", "value": "pass"}])
        other.question_ids.name = "Wet"
        self.assertEqual(check.questions[0]["name"], "Dry")
        self.assertEqual(check.action_check_again().questions[0]["name"], "Wet")

    def test_by_hand_needs_a_template(self):
        """A worksheet that asks nothing could never be answered, and would hold its transfer back for good."""
        questions = [{"name": "mine", "answer_type": "text", "required": False}]
        for vals in ({}, {"questions": questions}):
            with self.assertRaises(ValidationError):
                self._by_hand(**vals)
            with self.assertRaises(ValidationError):
                self._by_hand(self.manager, **vals)
        with self.assertRaises(ValidationError):
            self.env["pan.quality.check"].create(
                {"title": "x", "test_type": "worksheet"}
            )
        check = self._by_hand(template_id=self.template.id, questions=questions)
        self.assertEqual(check.questions, self.template.questions)
        with self.assertRaises(UserError):
            check.template_id = False

    def test_never_empty(self):
        with self.assertRaises(ValidationError):
            self.question.unlink()
        with self.assertRaises(ValidationError):
            self.env["pan.quality.template"].create({"name": "x"})

    def test_rights(self):
        """It changes what every control point asks, so for who may change them all."""
        for user in (self.worker, self.quality_user):
            for call in (
                lambda t: t.write({"name": "x"}),
                lambda t: t.copy(),
                lambda t: t.unlink(),
                lambda t: t.question_ids.write({"name": "x"}),
            ):
                with self.assertRaises(AccessError):
                    call(self.template.with_user(user))
        company = self.env["res.company"].create({"name": "Other"})
        self.template.company_id = False
        self.template.with_user(self.manager).name = "Shared"
        self.points[1].sudo().write(
            {
                "company_id": company.id,
                "product_ids": [(5, 0, 0)],
                "picking_type_ids": [
                    (
                        6,
                        0,
                        self.env["stock.picking.type"]
                        .search([("company_id", "=", company.id)], limit=1)
                        .ids,
                    )
                ],
            }
        )
        for call in (
            lambda t: t.write({"name": "x"}),
            lambda t: t.question_ids.write({"name": "x"}),
            lambda t: t.question_ids.copy(),
        ):
            with self.assertRaises(AccessError):
                call(self.template.with_user(self.manager))
        copied = self.template.with_user(self.manager).copy()
        self.assertEqual(copied.questions, self.template.questions)
        copied.question_ids.name = "Mine"

    def test_other_company(self):
        company = self.env["res.company"].create({"name": "Other"})
        secret = self._template(company_id=company.id)
        with self.assertRaises(AccessError):
            secret.with_user(self.quality_user).read(["questions"])
        with self.assertRaises(AccessError):
            secret.question_ids.with_user(self.quality_user).read(["name"])
        with self.assertRaises(UserError):
            self._by_hand(template_id=secret.id)

    def test_company_of_who_uses_it(self):
        """A template cannot be taken from the control points and open checks of another company."""
        company = self.env["res.company"].create({"name": "Other"})
        self.template.company_id = False
        point = self.points[0]
        point.write({"title": "Mine", "active": False})
        with self.assertRaisesRegex(ValidationError, "Mine"):
            self.template.company_id = company
        self.template.company_id = self.company
        shared = self._template(company_id=False)
        check = self._by_hand(template_id=shared.id)
        with self.assertRaisesRegex(ValidationError, check.name):
            shared.company_id = company
        shared.company_id = self.company
        shared.company_id = False
        check.sudo().unlink()
        shared.company_id = company

    def test_take_over(self):
        """The same questions are the same template."""
        point = self._point(questions=self.template.questions)
        self.assertEqual(point.template_id, self.template)
        point.questions = [{**self.template.questions[0], "name": "Dry"}]
        self.assertEqual(point.question_ids.name, "Dry")
        self.assertNotEqual(point.template_id, self.template)
        self.assertEqual(self.question.name, "Clean")
