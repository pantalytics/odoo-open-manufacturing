# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import Command, api, fields, models
from odoo.exceptions import ValidationError

from .quality_question import QUESTION


class PanQualityTemplate(models.Model):
    """The questions of a worksheet, for as many control points and checks as want to ask them. An open check asks
    what its template says now, an answered one keeps the questions it had."""

    _name = "pan.quality.template"
    _description = "Worksheet Template"
    _order = "name, id"

    name = fields.Char(required=True)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one(
        "res.company", index=True, default=lambda self: self.env.company
    )
    question_ids = fields.One2many(
        "pan.quality.question", "template_id", "Question Lines", copy=True
    )
    questions = fields.Json(compute="_compute_questions")
    point_ids = fields.One2many("pan.quality.point", "template_id", copy=False)

    @api.depends("question_ids.sequence", *(f"question_ids.{n}" for n in QUESTION))
    def _compute_questions(self):
        for template in self:
            template.questions = [
                {name: question[name] for name in QUESTION}
                for question in template.question_ids.sorted(
                    lambda q: (q.sequence, q._origin.id or 0)
                )
            ]

    @api.constrains("name", "question_ids")
    def _check_questions(self):
        for template in self:
            if not template.question_ids:
                raise ValidationError(self.env._("%s: add a question.", template.name))

    def copy_data(self, default=None):
        rows = super().copy_data(default)
        if "name" not in (default or {}):
            for template, vals in zip(self, rows, strict=True):
                vals["name"] = self.env._("%s (copy)", template.name)
        return rows

    def write(self, vals):
        self._check_may_change()
        # The questions are looked at when all of them are written.
        return super(
            PanQualityTemplate, self.with_context(pan_template_write=True)
        ).write(vals)

    def _points(self):
        return self.sudo().with_context(active_test=False).point_ids

    def _check_may_change(self):
        """It changes what all these control points ask, so for who may change each of them."""
        self.check_access("write")
        self._points().with_env(self.env).check_access("write")

    def _questions_changed(self):
        # While a list of questions is replaced there are none for a moment.
        for template in self.filtered("questions"):
            points = template._points()
            open_checks = [
                ("state", "=", "none"),
                ("point_id", "=", False),
                ("template_id", "=", template.id),
            ]
            by_hand = self.env["pan.quality.check"].sudo().search(open_checks)
            by_hand.write({"questions": template.questions})
            points.with_env(self.env)._questions_changed()


class PanQualityPoint(models.Model):
    _inherit = "pan.quality.point"

    template_id = fields.Many2one(
        "pan.quality.template",
        "Worksheet Template",
        check_company=True,
        index="btree_not_null",
        ondelete="restrict",
        tracking=True,
    )
    question_ids = fields.One2many(
        related="template_id.question_ids", string="Question Lines"
    )
    questions = fields.Json(compute="_compute_questions", inverse="_inverse_questions")

    @api.depends("template_id.questions")
    def _compute_questions(self):
        for point in self:
            point.questions = point.template_id.questions or []

    def _inverse_questions(self):
        """Take over what another control point asks: with its template, or with one that asks the same."""
        for point in self:
            questions = point.questions or []
            templates = self.env["pan.quality.template"].sudo()
            company = point.company_id.id
            same = templates.search([("company_id", "in", [False, company])]).filtered(
                lambda t, questions=questions: t.questions == questions
            )
            if questions and not same:
                same = templates.create(
                    {
                        "name": point.title,
                        "company_id": company,
                        "question_ids": [
                            Command.create({**question, "sequence": number})
                            for number, question in enumerate(questions)
                        ],
                    }
                )
            point.template_id = same[:1].id if questions else False

    @api.constrains("test_type", "template_id")
    def _check_questions(self):
        for point in self:
            if point.test_type == "worksheet" and not point.template_id:
                raise ValidationError(
                    self.env._("%s: choose a worksheet template.", point.title)
                )

    @api.model
    def _check_values_names(self):
        return [*super()._check_values_names(), "template_id", "questions"]

    def _questions_changed(self):
        for point in self:
            checks = point.sudo().check_ids.filtered(lambda c: c.state == "none")
            if checks:
                checks.write({"questions": point.sudo().questions})


class PanQualityCheck(models.Model):
    _inherit = "pan.quality.check"

    template_id = fields.Many2one(
        "pan.quality.template",
        "Worksheet Template",
        check_company=True,
        index="btree_not_null",
        ondelete="set null",
    )

    @api.model
    def _protected_fields(self):
        return super()._protected_fields() | {"template_id"}

    @api.model
    def _by_hand_values(self, vals):
        """The questions are those of the template, whatever else is said."""
        more = super()._by_hand_values(vals)
        if vals.get("test_type") != "worksheet":
            return {**more, "template_id": False, "questions": False}
        if self.env.su and vals.get("questions"):
            return more
        template = self.env["pan.quality.template"].browse(vals.get("template_id"))
        return {**more, "questions": template.questions}

    @api.constrains("test_type", "questions")
    def _check_questions(self):
        for check in self:
            if check.test_type == "worksheet" and not check.questions:
                raise ValidationError(
                    self.env._("%s: choose a worksheet template.", check.title)
                )

    def action_check_again(self):
        again = super().action_check_again()
        check = again.sudo()
        if check.template_id and not check.point_id:
            check.questions = check.template_id.questions
        return again
