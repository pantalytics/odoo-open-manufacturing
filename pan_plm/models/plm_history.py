# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models


class PanPlmChange(models.Model):
    """Who applied it. The responsible is somebody else as often as not."""

    _inherit = "pan.plm.change"

    applied_user_id = fields.Many2one(
        "res.users",
        "Applied By",
        readonly=True,
        copy=False,
        help="Who applied it, or who planned it for its date.",
    )

    @api.model
    def _protected_fields(self):
        return super()._protected_fields() | {"applied_user_id"}

    def write(self, vals):
        if vals.get("state") == "progress":
            # Not applied, or not on that date any more.
            vals = {**vals, "applied_user_id": False}
        return super().write(vals)

    def action_apply(self):
        result = super().action_apply()
        through = self.sudo().filtered(lambda c: c.state in ("scheduled", "done"))
        through.applied_user_id = self.env.user
        return result


class MrpBom(models.Model):
    """Every version knows the changes of all versions: which one was used on a day, who applied it, and what is coming."""

    _inherit = "mrp.bom"

    pan_change_count = fields.Integer(
        "Engineering Changes Count", compute="_compute_pan_change_count"
    )

    @api.depends("pan_change_ids", "pan_previous_bom_id", "pan_change_id")
    def _compute_pan_change_count(self):
        for bom in self:
            count = bom.pan_change_ids.search_count(bom._pan_history())
            bom.pan_change_count = count

    def _pan_versions(self):
        """The versions before and after this one, also those that are not used yet or never were."""
        found = versions = self.sudo().with_context(active_test=False)
        while found:
            found = (
                found.pan_previous_bom_id
                | found.search([("pan_previous_bom_id", "in", found.ids)])
                | found.pan_change_ids.new_bom_id
                | found.pan_change_id.bom_id
            ) - versions
            versions |= found
        return versions

    def _pan_history(self):
        versions = self._pan_versions().ids
        return ["|", ("bom_id", "in", versions), ("new_bom_id", "in", versions)]

    def action_pan_changes(self):
        self.ensure_one()
        action = self.env["ir.actions.act_window"]._for_xml_id("pan_plm.action_change")
        current = self
        if self._pan_waits():
            current = self.sudo().pan_change_id.bom_id.sudo(self.env.su)
        current = current._pan_now()
        history = self.env.ref("pan_plm.view_change_history_list")
        return dict(
            action,
            view_mode="list,kanban,form",
            views=[(history.id, "list"), (False, "kanban"), (False, "form")],
            domain=self._pan_history(),
            context={
                "default_bom_id": current.id,
                "default_product_tmpl_id": current.product_tmpl_id.id,
            },
        )
