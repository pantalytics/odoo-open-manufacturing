# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import fields, models


class PanQualityTeam(models.Model):
    _name = "pan.quality.team"
    _description = "Quality Team"
    _order = "sequence, id"

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    color = fields.Integer()
    company_id = fields.Many2one("res.company", index=True)
    user_ids = fields.Many2many("res.users", string="Members")


class PanQualityReason(models.Model):
    _name = "pan.quality.reason"
    _description = "Root Cause"
    _order = "sequence, id"

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)


class PanQualityTag(models.Model):
    _name = "pan.quality.tag"
    _description = "Quality Tag"
    _order = "name"

    name = fields.Char(required=True, translate=True)
    color = fields.Integer()

    _name_uniq = models.Constraint("unique (name)", "This tag exists already.")


class PanQualityAlertStage(models.Model):
    _name = "pan.quality.alert.stage"
    _description = "Quality Alert Stage"
    _order = "sequence, id"

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    fold = fields.Boolean("Folded")
    done = fields.Boolean("Closed", help="An alert in this stage is closed.")
    team_ids = fields.Many2many(
        "pan.quality.team", string="Teams", help="Empty: all teams."
    )
