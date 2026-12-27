# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import math

from markupsafe import Markup

from odoo import Command, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import float_round

ANSWER_TYPES = [("pass_fail", "Pass or Fail"), ("measure", "Measure"), ("text", "Text")]
QUESTION = ("name", "answer_type", "minimum", "maximum", "unit", "required")


class PanQualityQuestion(models.Model):
    """One line of the worksheet of a control point."""

    _name = "pan.quality.question"
    _description = "Worksheet Question"
    _order = "sequence, id"

    point_id = fields.Many2one(
        "pan.quality.point",
        "Control Point",
        required=True,
        index=True,
        ondelete="cascade",
    )
    sequence = fields.Integer(default=10)
    name = fields.Char("Question", required=True)
    answer_type = fields.Selection(
        ANSWER_TYPES, "Answer", required=True, default="pass_fail"
    )
    minimum = fields.Float(digits=(16, 6))
    maximum = fields.Float(
        digits=(16, 6), help="Minimum and maximum both zero: every measure is good."
    )
    unit = fields.Char("Unit of Measure")
    required = fields.Boolean(default=True)

    @api.constrains("answer_type", "minimum", "maximum")
    def _check_limits(self):
        for question in self:
            if (
                question.answer_type == "measure"
                and question.minimum > question.maximum
            ):
                raise ValidationError(
                    self.env._("%s: the minimum is above the maximum.", question.name)
                )

    # Who may change the control point may change its questions, also without going through it.

    @api.model_create_multi
    def create(self, vals_list):
        questions = super().create(vals_list)
        questions.point_id._questions_changed()
        return questions

    def write(self, vals):
        points = self.point_id
        points.check_access("write")
        result = super().write(vals)
        (points | self.point_id)._questions_changed()
        return result

    def unlink(self):
        points = self.point_id
        points.check_access("write")
        result = super().unlink()
        points._questions_changed()
        return result


class PanQualityPoint(models.Model):
    _inherit = "pan.quality.point"

    question_ids = fields.One2many(
        "pan.quality.question", "point_id", "Question Lines", copy=True
    )
    questions = fields.Json(compute="_compute_questions", inverse="_inverse_questions")

    @api.depends("question_ids.sequence", *(f"question_ids.{n}" for n in QUESTION))
    def _compute_questions(self):
        for point in self:
            point.questions = [
                {name: question[name] for name in QUESTION}
                for question in point.question_ids.sorted(
                    lambda q: (q.sequence, q._origin.id or 0)
                )
            ]

    def _inverse_questions(self):
        for point in self:
            point.question_ids = [Command.clear()] + [
                Command.create({**question, "sequence": number})
                for number, question in enumerate(point.questions or [])
            ]

    @api.constrains("test_type", "question_ids")
    def _check_questions(self):
        for point in self:
            if point.test_type == "worksheet" and not point.question_ids:
                raise ValidationError(self.env._("%s: add a question.", point.title))

    @api.model
    def _check_values_names(self):
        return [*super()._check_values_names(), "questions"]

    def _questions_changed(self):
        self.check_access("write")
        for point in self:
            checks = point.sudo().check_ids.filtered(lambda c: c.state == "none")
            if checks:
                checks.write({"questions": point.questions})


class PanQualityCheck(models.Model):
    """A worksheet: several questions in one check. It passes when every answer is good. Questions and answers are kept
    on the check together, so that a filled in worksheet stays what it was."""

    _inherit = "pan.quality.check"

    questions = fields.Json(readonly=True)
    answers = fields.Json("Answer Values", readonly=True, copy=False)
    answers_table = fields.Html("Answers", compute="_compute_answers_table")

    @api.model
    def _protected_fields(self):
        return super()._protected_fields() | {"questions", "answers"}

    def _answer(
        self,
        result=None,
        measure=None,
        picture=None,
        note=None,
        answers=None,
        **extra,
    ):
        if self.sudo().test_type == "worksheet":
            answers = self.sudo()._judge_answers(answers)
            failed = any(answer["state"] == "fail" for answer in answers)
            result, extra = "fail" if failed else "pass", {**extra, "answers": answers}
        return super()._answer(result, measure, picture, note, **extra)

    def _judge_answers(self, answers):
        """Each answer with what it says: pass, fail, or none when there is nothing to judge.
        `answers`: a name and a value for each question, in their order."""
        questions = self.questions or []
        if not questions:
            raise UserError(self.env._("%s has no questions.", self.title))
        given = answers if isinstance(answers, list) else []
        given = [one if isinstance(one, dict) else {} for one in given]
        if given and [one.get("name") for one in given] != [
            question["name"] for question in questions
        ]:
            raise UserError(
                self.env._("%s: the questions have changed. Check again.", self.title)
            )
        judged = []
        for number, question in enumerate(questions):
            value = given[number].get("value") if given else None
            value, state = self._judge_answer(question, value)
            if value is None and question["required"]:
                raise UserError(self.env._("%s: give an answer.", question["name"]))
            judged.append({"name": question["name"], "value": value, "state": state})
        return judged

    def _judge_answer(self, question, value):
        kind = question["answer_type"]
        if value is None or value == "":
            return None, "none"
        if kind == "pass_fail" and value in ("pass", "fail"):
            return value, value
        if kind == "text" and isinstance(value, str):
            text = value.strip()[:5000]
            return text or None, "none"
        number = isinstance(value, int | float) and not isinstance(value, bool)
        if kind == "measure" and number and math.isfinite(value):
            value = float_round(value, precision_digits=6)
            low, high = question["minimum"], question["maximum"]
            if not self._is_limited(low, high):
                return value, "none"
            return value, "pass" if self._is_inside(value, low, high) else "fail"
        raise UserError(self.env._("%s: this is not an answer.", question["name"]))

    def _outside_limits(self, measure, extra):
        if self.test_type != "worksheet":
            return super()._outside_limits(measure, extra)
        return [
            f"{question['name']}: {text}"
            for question, answer in zip(self.questions, extra["answers"], strict=True)
            if question["answer_type"] == "measure" and answer["value"] is not None
            for text in self._outside(
                answer["value"],
                question["minimum"],
                question["maximum"],
                question["unit"],
            )
        ]

    def _question_limits(self, question):
        low, high = question["minimum"], question["maximum"]
        if question["answer_type"] != "measure" or not self._is_limited(low, high):
            return ""
        return self.env._(
            "%(low)s to %(high)s %(unit)s",
            low=self._number_text(low),
            high=self._number_text(high),
            unit=question["unit"] or "",
        ).strip()

    def _worksheet_rows(self):
        """The questions as a person reads them, with their answers when those are there."""
        self.ensure_one()
        questions = self.questions or []
        answers = self.answers or [{}] * len(questions)
        words = {"pass": self.env._("Pass"), "fail": self.env._("Fail")}
        rows = []
        for question, answer in zip(questions, answers, strict=False):
            value = answer.get("value")
            if question["answer_type"] == "measure" and value is not None:
                unit = question["unit"] or ""
                value = f"{self._number_text(value)} {unit}".strip()
            elif question["answer_type"] == "pass_fail":
                value = words.get(value)
            rows.append(
                {
                    "name": question["name"],
                    "type": question["answer_type"],
                    "unit": question["unit"] or "",
                    "required": question["required"],
                    "limits": self._question_limits(question),
                    "answer": value or "",
                    "state": answer.get("state", "none"),
                }
            )
        return rows

    @api.depends_context("lang")
    @api.depends("questions", "answers")
    def _compute_answers_table(self):
        colors = {"pass": "text-success", "fail": "text-danger"}
        for check in self:
            rows = check._worksheet_rows() if check.test_type == "worksheet" else []
            check.answers_table = rows and Markup(
                '<table class="table table-sm"><tbody>%s</tbody></table>'
            ) % Markup("").join(
                Markup(
                    '<tr><td>%s</td><td class="text-muted">%s</td><td class="fw-bold %s">%s</td></tr>'
                )
                % (
                    row["name"],
                    row["limits"],
                    colors.get(row["state"], ""),
                    row["answer"],
                )
                for row in rows
            )
