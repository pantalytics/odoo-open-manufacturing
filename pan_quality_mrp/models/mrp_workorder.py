# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models


class MrpWorkorder(models.Model):
    _inherit = "mrp.workorder"

    pan_check_ids = fields.One2many("pan.quality.check", "workorder_id", "Checks")
    pan_check_todo = fields.Integer("Checks To Do", compute="_compute_pan_check_todo")

    @api.depends("pan_check_ids.state", "pan_check_ids.replaced_by_id")
    def _compute_pan_check_todo(self):
        for workorder in self:
            workorder.pan_check_todo = len(
                workorder.sudo().pan_check_ids.filtered(
                    lambda c: c.state == "none" and not c.replaced_by_id
                )
            )

    def write(self, vals):
        if vals.get("state") == "done":
            self.filtered(lambda w: w.state != "done")._pan_guard()
        return super().write(vals)

    def _pan_guard(self):
        """Every way to finish a work order ends here."""
        for production in self.production_id:
            production._pan_touch()
            production._pan_sync_checks()
            mine = self.filtered(lambda w, p=production: w.production_id == p)
            production._pan_refuse(mine.sudo().pan_check_ids)

    def action_pan_quality_checks(self):
        """The checks of this work order: the dialog when there is something to do, else the list."""
        self.ensure_one()
        self.production_id.check_access("write")
        self.production_id._pan_sync_checks()
        todo = self.pan_check_ids.filtered(
            lambda c: c.state == "none" and not c.replaced_by_id
        )
        if todo:
            return todo.action_open_wizard()
        action = self.env["ir.actions.act_window"]._for_xml_id(
            "pan_quality.action_check"
        )
        return dict(action, domain=[("id", "in", self.pan_check_ids.ids)], context={})
