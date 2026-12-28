# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import Form, tagged

from .common import QualityCommon


@tagged("post_install", "-at_install")
class TestWorksheetQuestions(QualityCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.template = cls._template(
            [
                (0, 0, {"name": "Clean", "sequence": 1}),
                (
                    0,
                    0,
                    {
                        "name": "Depth",
                        "sequence": 2,
                        "answer_type": "measure",
                        "minimum": 1,
                        "maximum": 2.5,
                        "unit": "mm",
                    },
                ),
                (
                    0,
                    0,
                    {
                        "name": "Remark",
                        "sequence": 3,
                        "answer_type": "text",
                        "required": False,
                    },
                ),
            ]
        )
        cls.point = cls._point(test_type="worksheet", template_id=cls.template.id)

    def _give(self, check, clean="pass", depth=2, remark=None, confirmed=False):
        values = {"Clean": clean, "Depth": depth, "Remark": remark}
        answers = [{"name": name, "value": value} for name, value in values.items()]
        return check.with_user(self.worker)._answer(
            answers=answers, confirmed=confirmed
        )

    def test_rule(self):
        """It passes when every answer is good; a text is never wrong."""
        for clean, depth, state in (
            ("pass", 1, "pass"),
            ("pass", 2.5, "pass"),
            ("pass", 2.500001, "fail"),
            ("pass", 0, "fail"),
            ("fail", 2, "fail"),
        ):
            check = self._receipt().pan_check_ids
            self.assertEqual(self._give(check, clean, depth, "bad", True), state)
            self.assertEqual(check.state, state)
        self.assertEqual(
            [(a["value"], a["state"]) for a in check.answers],
            [("fail", "fail"), (2, "pass"), ("bad", "none")],
        )
        self.assertIn("1 to 2.5 mm", check.answers_table)

    def test_measure_outside_the_limits_is_asked(self):
        check = self._receipt().pan_check_ids
        with self.assertRaisesRegex(UserError, "Depth: You measured 3 mm"):
            self._give(check, depth=3)
        self.assertEqual((check.state, check.answers), ("none", False))
        self.assertEqual(self._give(check, "fail"), "fail", "only a measure is asked")

    def test_refused(self):
        check = self._receipt().pan_check_ids
        for clean, depth in (
            (None, 2),
            ("pass", None),
            ("yes", 2),
            ("pass", "2"),
            ("pass", True),
            ("pass", float("nan")),
        ):
            with self.assertRaises(UserError):
                self._give(check, clean, depth)
        for wrong in (None, [], "x", [None], [{"name": "Clean", "value": "pass"}]):
            with self.assertRaises(UserError):
                check._answer("pass", answers=wrong)
        with self.assertRaises(UserError):
            check.action_pass()
        with self.assertRaisesRegex(UserError, "only answered"):
            check.with_user(self.quality_user).write({"answers": [], "questions": []})
        self.assertEqual((check.state, check.answers), ("none", False))

    def test_questions_change(self):
        """An open check asks what the control point says now, a given answer stays what it was."""
        done, open_check = self._receipt().pan_check_ids, self._receipt().pan_check_ids
        self._give(done)
        by_hand = self.env["pan.quality.check"].create(
            {"title": "x", "test_type": "worksheet", "template_id": self.template.id}
        )
        self.template.question_ids[0].name = "Very clean"
        self.assertEqual(open_check.questions[0]["name"], "Very clean")
        self.assertEqual(by_hand.questions, open_check.questions)
        self.assertEqual(done.questions[0]["name"], "Clean")
        with self.assertRaisesRegex(UserError, "have changed"):
            self._give(open_check)
        self.template.question_ids[2].unlink()
        self.assertEqual(len(open_check.questions), 2)
        copied = self.point.copy()
        self.assertEqual(copied.questions, self.point.questions)

    def test_rights(self):
        question = self.template.question_ids[0]
        for call in (
            lambda q: q.write({"name": "x"}),
            lambda q: q.unlink(),
            lambda q: q.copy(),
        ):
            with self.assertRaises(AccessError):
                call(question.with_user(self.worker))
        self.assertEqual(question.with_user(self.worker).name, "Clean")
        company = self.env["res.company"].create({"name": "Other"})
        self.manager.write({"company_ids": [(4, company.id)], "company_id": company.id})
        with self.assertRaises(AccessError):
            question.with_user(self.manager).with_company(company).write({"name": "x"})

    def test_empty(self):
        with self.assertRaises(ValidationError):
            self._point(test_type="worksheet")
        with self.assertRaises(ValidationError):
            self.template.question_ids = [(5, 0, 0)]
        with self.assertRaises(ValidationError):
            self.template.question_ids[1].minimum = 3

    def test_on_a_receipt(self):
        """Validate, fail, again, booked."""
        self.point.failure_location_ids = self.stock.create(
            {"name": "Rejected", "location_id": self.stock.id}
        )
        picking = self._receipt()
        action = picking.with_user(self.worker).button_validate()
        form = Form.from_action(self.env(user=self.worker), action)
        self.assertEqual(len(form.question_ids), 3)
        with form.question_ids.edit(0) as line:
            line.result = "pass"
        with form.question_ids.edit(1) as line:
            line.answer = "much"
        wizard = form.save()
        with self.assertRaisesRegex(UserError, "enter a number"):
            wizard.action_pass()
        wizard.question_ids[1].answer = "3"
        wizard.action_pass()
        self.assertEqual((wizard.phase, picking.pan_check_state), ("confirm", "none"))
        wizard.action_correct_measure()
        self.assertEqual(wizard.question_ids.mapped("result")[0], "pass")
        wizard.action_pass()
        wizard.action_confirm_measure()
        self.assertEqual(wizard.phase, "failed")
        self.assertIn("3 mm", wizard.answers_table)
        wizard.action_check_again()
        self.assertEqual(wizard.question_ids.mapped("answer"), [False] * 3)
        wizard.question_ids[0].result = "pass"
        wizard.question_ids[1].answer = "1.5"
        wizard.action_pass()
        picking.with_user(self.worker).button_validate()
        self.assertEqual(picking.state, "done")
        self.assertEqual(picking.pan_check_ids.mapped("state").count("fail"), 1)
