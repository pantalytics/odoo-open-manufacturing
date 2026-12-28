# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import re

from odoo import Command, api, fields, models
from odoo.exceptions import UserError

from ..models.quality_question import ANSWER_TYPES

MEASURE = re.compile(r"[-+]?(\d+\.?\d*|\.\d+)", re.ASCII)


class PanQualityCheckWizard(models.TransientModel):
    _inherit = "pan.quality.check.wizard"

    question_ids = fields.One2many(
        "pan.quality.check.wizard.question", "wizard_id", "Questions"
    )
    answers_table = fields.Html(related="check_id.answers_table", related_sudo=False)

    @api.model
    def default_get(self, fields):
        values = super().default_get(fields)
        if "question_ids" in fields and values.get("check_id"):
            check = self.env["pan.quality.check"].browse(values["check_id"])
            values["question_ids"] = self._question_values(check)
        return values

    @api.model
    def _question_values(self, check):
        rows = check._worksheet_rows() if check.test_type == "worksheet" else []
        return [Command.clear()] + [
            Command.create(
                {
                    "name": row["name"],
                    "answer_type": row["type"],
                    "limits": row["limits"] or row["unit"],
                    "required": row["required"],
                }
            )
            for row in rows
        ]

    def _ask_values(self, check):
        return {
            **super()._ask_values(check),
            "question_ids": self._question_values(check),
        }

    def _answer_values(self):
        if self.test_type != "worksheet":
            return super()._answer_values()
        return {
            "answers": [
                {"name": question.name, "value": question._value()}
                for question in self.question_ids
            ]
        }


class PanQualityCheckWizardQuestion(models.TransientModel):
    _name = "pan.quality.check.wizard.question"
    _inherit = "pan.quality.dialog"
    _description = "Worksheet Answer"
    _order = "id"

    wizard_id = fields.Many2one("pan.quality.check.wizard", ondelete="cascade")
    name = fields.Char("Question", required=True, readonly=True)
    answer_type = fields.Selection(ANSWER_TYPES, required=True, readonly=True)
    limits = fields.Char("Allowed", readonly=True)
    required = fields.Boolean(readonly=True)
    result = fields.Selection([("pass", "Pass"), ("fail", "Fail")])
    answer = fields.Char()

    def _value(self):
        self.ensure_one()
        if self.answer_type == "pass_fail":
            return self.result or None
        text = (self.answer or "").strip()
        if self.answer_type == "text" or not text:
            return text or None
        # As in the measure field: a dot and a comma both are the decimal sign, and nothing is a thousands sign.
        text = "".join(text.split()).replace(",", ".", 1).replace("\u2212", "-")
        if not MEASURE.fullmatch(text):
            raise UserError(self.env._("%s: enter a number.", self.name))
        return float(text)
