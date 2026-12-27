# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models
from odoo.exceptions import UserError


class PanPlmChange(models.Model):
    """Orders that nobody started yet can go to the new version. Somebody says so: they never do by themselves."""

    _inherit = "pan.plm.change"

    old_order_count = fields.Integer(
        "Orders with an Old Version", compute="_compute_old_order_count"
    )

    @api.depends("state", "new_bom_id.active")
    def _compute_old_order_count(self):
        for change in self:
            orders = self.env["mrp.production"]
            if change.state == "done" and change.new_bom_id.active:
                orders = orders.search(change._old_orders_domain())
            change.old_order_count = len(orders.filtered("pan_new_bom_id"))

    def _old_orders_domain(self):
        """The orders that are not closed, of every version before this one."""
        boms = bom = self.bom_id.sudo()
        while bom.pan_previous_bom_id - boms:
            bom = bom.pan_previous_bom_id
            boms |= bom
        return [("bom_id", "in", boms.ids), ("state", "not in", ("done", "cancel"))]

    def action_old_orders(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Orders with an Old Version"),
            "res_model": "mrp.production",
            "views": [
                (self.env.ref("pan_plm.view_old_order_list").id, "list"),
                (False, "form"),
            ],
            "domain": self._old_orders_domain(),
        }


class MrpProduction(models.Model):
    _inherit = "mrp.production"

    pan_new_bom_id = fields.Many2one(
        "mrp.bom", "New Version", compute="_compute_pan_new_bom_id"
    )
    pan_keeps_version = fields.Char(
        "Keeps Its Version", compute="_compute_pan_new_bom_id"
    )

    @api.depends("state", "bom_id.active")
    def _compute_pan_new_bom_id(self):
        for production in self:
            newer = production._pan_newer()
            reason = production._pan_why_not_moved() if newer else ""
            production.pan_keeps_version = reason
            production.pan_new_bom_id = newer if not reason else False

    def _pan_newer(self):
        """The version that replaced the one of this order."""
        none = self.env["mrp.bom"]
        bom = self.bom_id
        if self.state in ("done", "cancel") or not bom or bom.active:
            return none
        newer = bom._pan_now()
        return newer if newer.active and newer != bom else none

    def _pan_why_not_moved(self):
        """What was done for this order already, or changed on it by hand, or nothing."""
        moves = self.sudo().move_raw_ids | self.sudo().move_finished_ids
        brought = moves.move_orig_ids
        if self.bom_id.type == "subcontract":
            return self.env._("With the subcontractor")
        if self.sudo().workorder_ids.filtered(
            lambda w: (
                w.state in ("progress", "done", "cancel")
                or w.time_ids
                or w.qty_produced
            )
        ):
            return self.env._("Work order started")
        if (
            self.state not in ("draft", "confirmed")
            or self.qty_producing
            or moves.filtered(lambda m: m.state == "done")
        ):
            return self.env._("Production started")
        if (moves | brought).move_line_ids.filtered("picked"):
            return self.env._("Components picked")
        if self.sudo().scrap_ids:
            return self.env._("Components scrapped")
        return self._pan_changed_by_hand()

    def action_pan_new_version(self):
        """Make these orders with the current version. One that was started stays as it is, and is named."""
        self.check_access("write")
        self._pan_take_rows()
        kept = self.browse()
        for production in self:
            newer = production._pan_newer()
            if newer and not production._pan_why_not_moved():
                production._pan_move_to(newer)
            else:
                kept |= production
        if not kept:
            return {"type": "ir.actions.client", "tag": "soft_reload"}
        text = "\n".join(
            f"{production.name}: "
            + (
                production._pan_why_not_moved()
                if production._pan_newer()
                else self.env._("No newer version")
            )
            for production in kept
        )
        if kept == self:
            raise UserError(text)
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "type": "warning",
                "title": self.env._("These keep their version"),
                "message": text,
                "sticky": True,
                "next": {"type": "ir.actions.client", "tag": "soft_reload"},
            },
        }

    def _pan_take_rows(self):
        """Who starts or picks one of these at the same moment writes one of these rows: the second is run again, and
        sees what the first one did."""
        self.env.flush_all()
        for table, column in (
            ("mrp_production", "id"),
            ("mrp_workorder", "production_id"),
            ("stock_move", "raw_material_production_id"),
            ("stock_move", "production_id"),
        ):
            self.env.cr.execute(
                f"UPDATE {table} SET write_date = write_date WHERE {column} IN %s",
                [tuple(self.ids)],
            )
        self.env.invalidate_all()

    def _pan_move_to(self, bom):
        """As Odoo's own Update BoM does, with the new version. What was reserved is reserved again as far as it is
        needed, the same lots first."""
        self.ensure_one()
        old = self.bom_id
        planned = self.is_planned
        reserved = self._pan_component_moves().filtered("move_line_ids")
        same = self._pan_reserved()
        reserved._do_unreserve()
        self._link_bom(bom)
        self._pan_link_rest()
        self.is_outdated_bom = False
        if planned:
            self._plan_workorders(replan=True)
        if reserved:
            self._pan_reserve_again(same)
        self.message_post(
            body=self.env._(
                "From version %(old)s to version %(new)s.",
                old=old.pan_version,
                new=bom.pan_version,
            )
        )
