# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import fields, models


class PanPlmType(models.Model):
    _name = "pan.plm.type"
    _description = "Engineering Change Type"
    _order = "sequence, id"

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    color = fields.Integer()
    stage_ids = fields.Many2many("pan.plm.stage", string="Stages")
    change_count = fields.Integer("Open Changes", compute="_compute_change_count")

    def _compute_change_count(self):
        counts = dict(
            self.env["pan.plm.change"]._read_group(
                [("type_id", "in", self.ids), ("state", "not in", ("done", "cancel"))],
                ["type_id"],
                ["__count"],
            )
        )
        for kind in self:
            kind.change_count = counts.get(kind, 0)

    def action_changes(self):
        """Its changes; with `pan_filter` only those of a number on its card."""
        self.ensure_one()
        action = self.env["ir.actions.act_window"]._for_xml_id("pan_plm.action_change")
        context = {"default_type_id": self.id}
        if name := self.env.context.get("pan_filter"):
            context[f"search_default_{name}"] = 1
        return dict(
            action,
            name=self.name,
            domain=[("type_id", "=", self.id)],
            context=context,
        )


class PanPlmStage(models.Model):
    _name = "pan.plm.stage"
    _description = "Engineering Change Stage"
    _order = "sequence, id"

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    fold = fields.Boolean("Folded")
    description = fields.Text(translate=True)
    type_ids = fields.Many2many(
        "pan.plm.type", string="Types", help="Empty: every type of change."
    )
    allow_apply = fields.Boolean(
        "Changes Can Be Applied", help="In this stage the change can be applied."
    )
    is_final = fields.Boolean(
        "Applied Changes", help="Where a change goes when it is applied."
    )
    allow_own_approval = fields.Boolean(
        "Approve Own Changes",
        default=True,
        help="An approver can also approve a change of their own.",
    )
    role_ids = fields.One2many("pan.plm.role", "stage_id", "Approvals", copy=True)


class PanPlmRole(models.Model):
    """Who has to say yes in a stage: one of these people."""

    _name = "pan.plm.role"
    _description = "Engineering Change Approval Role"
    _order = "sequence, id"

    name = fields.Char("Role", required=True, translate=True)
    sequence = fields.Integer(default=10)
    stage_id = fields.Many2one(
        "pan.plm.stage", required=True, index=True, ondelete="cascade"
    )
    user_ids = fields.Many2many(
        "res.users",
        string="Users",
        required=True,
        domain=lambda self: [
            ("all_group_ids", "in", self.env.ref("pan_plm.group_user").id)
        ],
    )
    is_required = fields.Boolean("Required", default=True)


class PanPlmTag(models.Model):
    _name = "pan.plm.tag"
    _description = "Engineering Change Tag"
    _order = "name"

    name = fields.Char(required=True, translate=True)
    color = fields.Integer()

    _name_unique = models.Constraint("unique (name)", "This tag exists already.")
