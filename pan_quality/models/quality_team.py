# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from ast import literal_eval

from odoo import api, fields, models


class PanQualityTeam(models.Model):
    _name = "pan.quality.team"
    _description = "Quality Team"
    _inherit = ["mail.alias.mixin.optional", "mail.thread"]
    _order = "sequence, id"

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    color = fields.Integer()
    company_id = fields.Many2one("res.company", index=True)
    user_ids = fields.Many2many("res.users", string="Members")
    alias_id = fields.Many2one(help="A mail to this address makes a quality alert.")
    alias_contact = fields.Selection(
        related="alias_id.alias_contact", readonly=False, string="Accept Emails From"
    )
    check_count = fields.Integer("Checks To Do", compute="_compute_counts")
    alert_count = fields.Integer("Open Alerts", compute="_compute_counts")

    @api.model
    def _usual(self, company):
        """The team when nobody chooses one."""
        return self.search(
            [("company_id", "in", [False, company.id])],
            order="company_id, sequence, id",
            limit=1,
        )

    @api.depends_context("uid", "allowed_company_ids")
    def _compute_counts(self):
        """What the list behind the number shows this user."""
        counts = [
            dict(
                self.env[model]._read_group(
                    [("team_id", "in", self.ids), *domain], ["team_id"], ["__count"]
                )
            )
            for model, domain in (
                ("pan.quality.check", [("state", "=", "none")]),
                ("pan.quality.alert", [("is_closed", "=", False)]),
            )
        ]
        for team in self:
            team.check_count, team.alert_count = (
                count.get(team, 0) for count in counts
            )

    def _alias_get_creation_values(self):
        values = super()._alias_get_creation_values()
        values["alias_model_id"] = self.env["ir.model"]._get_id("pan.quality.alert")
        if self.id:
            defaults = literal_eval(self.alias_defaults or "{}")
            values["alias_defaults"] = {**defaults, "team_id": self.id}
        return values
