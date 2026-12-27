# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from ast import literal_eval

from odoo import api, fields, models
from odoo.exceptions import UserError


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
        return self.with_context(active_test=True).search(
            [("company_id", "in", [False, company.id])],
            order="company_id, sequence, id",
            limit=1,
        )

    def _serves(self, company):
        """Whether the overview shows this team to that company."""
        return self.active and self.company_id in (company, company.browse())

    def write(self, vals):
        result = super().write(vals)
        if {"active", "company_id"} & vals.keys():
            self._hand_over()
        return result

    @api.ondelete(at_uninstall=False)
    def _unlink_hand_over(self):
        self.write({"active": False})

    def _hand_over(self):
        """The checks to do of a team that is not in the overview any more go to the usual one."""
        domain = [("team_id", "in", self.ids), ("state", "=", "none")]
        checks = self.env["pan.quality.check"].sudo().search(domain)
        checks = checks.filtered(lambda c: not c.team_id._serves(c.company_id))
        for company in checks.company_id:
            if not self.sudo()._usual(company):
                raise UserError(
                    self.env._(
                        "%s has quality checks to do, and there is no other team.",
                        ", ".join(self.mapped("display_name")),
                    )
                )
        checks._fill_team()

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


class PanQualityCheck(models.Model):
    """The overview counts per team, so every check has one that is there."""

    _inherit = "pan.quality.check"

    @api.model_create_multi
    def create(self, vals_list):
        checks = super().create(vals_list)
        checks._fill_team()
        return checks

    def write(self, vals):
        result = super().write(vals)
        if "team_id" in vals:
            self._fill_team()
        return result

    def _fill_team(self):
        Team = self.env["pan.quality.team"].sudo()
        for check in self.sudo():
            company = check.company_id
            if not check.team_id._serves(company):
                check.team_id = Team._usual(company) or Team.create(
                    {"name": self.env._("Quality")}
                )
