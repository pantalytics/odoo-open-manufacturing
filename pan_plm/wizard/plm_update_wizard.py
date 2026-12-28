# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import Command, api, fields, models
from odoo.exceptions import UserError


class PanPlmUpdateWizard(models.TransientModel):
    _name = "pan.plm.update.wizard"
    _description = "Changed in the Meantime"

    change_id = fields.Many2one("pan.plm.change", required=True, readonly=True)
    seen = fields.Char(readonly=True)
    line_ids = fields.One2many("pan.plm.update.line", "wizard_id")

    @api.model
    def _open(self, change):
        wizard = self.create(
            {
                "change_id": change.id,
                "seen": change._current_state(),
                "line_ids": [
                    Command.create(
                        {
                            "kind": row["kind"],
                            "key": key,
                            "field_name": row["field_name"] or "",
                            "name": row["name"],
                            "action": row["action"],
                            "theirs": row["new_value"],
                            "mine": mine,
                        }
                    )
                    for key, row, mine in change._undone()
                ],
            }
        )
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Changed in the Meantime"),
            "res_model": self._name,
            "res_id": wizard.id,
            "view_mode": "form",
            "target": "new",
        }

    def action_confirm(self):
        self.ensure_one()
        change = self.change_id
        if any(not line.use for line in self.line_ids):
            raise UserError(self.env._("Choose on every line."))
        change._take_row()
        change._refuse_unless("progress", "scheduled")
        # The lines are a table that anybody who may open this can fill: only what there is to choose counts.
        uses = {
            (line.kind, line.key, line.field_name or ""): line.use
            for line in self.line_ids
        }
        asked = {
            (row["kind"], key, row["field_name"] or "")
            for key, row, _mine in change._undone()
        }
        if change._current_state() != self.seen or uses.keys() != asked:
            raise UserError(
                self.env._("It was changed since you opened it. Look at it again.")
            )
        change._bring_up_to_date({one for one, use in uses.items() if use == "theirs"})
        return {"type": "ir.actions.act_window_close"}

    def action_mine(self):
        self.line_ids.use = "mine"
        return self.action_confirm()

    def action_theirs(self):
        self.line_ids.use = "theirs"
        return self.action_confirm()


class PanPlmUpdateLine(models.TransientModel):
    _name = "pan.plm.update.line"
    _description = "Changed in the Meantime: one thing"

    wizard_id = fields.Many2one("pan.plm.update.wizard", ondelete="cascade")
    kind = fields.Char(readonly=True)
    key = fields.Char(readonly=True)
    field_name = fields.Char(readonly=True)
    field_label = fields.Char("Field", compute="_compute_field_label")
    name = fields.Char(readonly=True)
    action = fields.Selection(
        [("add", "Added"), ("remove", "Removed"), ("update", "Changed")],
        "What",
        readonly=True,
    )
    theirs = fields.Char("Current Version", readonly=True)
    mine = fields.Char("This Change", readonly=True)
    use = fields.Selection([("theirs", "Current Version"), ("mine", "This Change")])

    @api.depends("kind", "field_name")
    @api.depends_context("lang")
    def _compute_field_label(self):
        for line in self:
            line.field_label = self.env["pan.plm.change"]._field_label(
                line.kind, line.field_name
            )
