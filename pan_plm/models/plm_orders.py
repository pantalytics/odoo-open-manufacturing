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
        return self._pan_changed_by_hand() or self._pan_other_by_version()

    def _pan_other_by_version(self):
        """What a new order of the new version would do in another place, or have bought or made for it."""
        newer = self._pan_newer()
        types = self.bom_id.picking_type_id | self.picking_type_id
        if newer.picking_type_id - types:
            return self.env._("Another operation type")
        if newer and self.sudo()._origin._pan_orders_other(newer):
            return self.env._("Components ordered")
        return ""

    def action_pan_new_version(self):
        """Make these orders with the current version. One that was started stays as it is, and is named."""
        self.check_access("write")
        self._pan_take_rows()
        kept = []
        for production in self:
            reason = production._pan_use_new_version()
            if reason:
                kept.append(f"{production.name}: {reason}")
        if not kept:
            return {"type": "ir.actions.client", "tag": "soft_reload"}
        text = "\n".join(kept)
        if len(kept) == len(self):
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

    def _pan_use_new_version(self):
        """It has what a new order of that version has, or it is as it was and this is why."""
        newer = self._pan_newer()
        if not newer:
            return self.env._("No newer version")
        reason = self._pan_why_not_moved()
        if reason:
            return reason
        try:
            with self.env.cr.savepoint():
                self._pan_move_to(newer)
                reason = self._pan_changed_by_hand()
                if reason:
                    raise UserError(reason)
        except UserError as error:
            return str(error)
        return ""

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
        """What was reserved is reserved again as far as it is needed, the same lots first. Where it is made stays."""
        self.ensure_one()
        old = self.bom_id
        planned = self.is_planned
        reserved = self._pan_component_moves().filtered("move_line_ids")
        same = self._pan_reserved()
        times = [
            (str(w.operation_id.id), w.duration_expected)
            for w in self.workorder_ids
            if w.operation_id.time_mode == "auto"
        ]
        reserved._do_unreserve()
        places = ("picking_type_id", "location_src_id", "location_dest_id")
        with self.env.protecting([self._fields[name] for name in places], self):
            if self.state == "draft":
                self._link_bom(bom)
                self._resequence_workorders()
            else:
                self._pan_fill_again(bom)
        key = self.env["pan.plm.snapshot"]._key
        for operation, minutes in times:
            self.workorder_ids.filtered(
                lambda w, operation=operation: (
                    w.operation_id.time_mode == "auto"
                    and key(w.operation_id, {operation: True}) == operation
                )
            ).duration_expected = minutes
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
