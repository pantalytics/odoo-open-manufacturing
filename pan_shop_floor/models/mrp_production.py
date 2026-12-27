# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import Command, models


class MrpProduction(models.Model):
    _inherit = "mrp.production"

    def copy(self, default=None):
        """A backorder is the rest of the same work and keeps its people; a duplicate is new work."""
        copies = super().copy(default)
        copies.workorder_ids.pan_assigned_employee_ids = False
        moves = copies.move_raw_ids | copies.move_finished_ids
        moves.filtered("additional").additional = False
        # Of a work order of this one: the new order has its own.
        moves.filtered(
            lambda m: m.workorder_id.production_id - copies
        ).workorder_id = False
        return copies

    def _split_productions(self, amounts=False, *args, **kwargs):
        """Odoo only looks at what came out of each work order. Here is what it does not know of work on the shop floor;
        any other order goes as Odoo does it."""
        asked = {production: production.product_qty for production in self}
        there = {w: w.qty_reported_from_previous_wo for w in self.workorder_ids}
        came_out = {w: w._pan_qty_out() for w in self.workorder_ids}
        by_hand = bool(amounts)
        productions = super()._split_productions(amounts, *args, **kwargs)
        # They come in this order: an order, its backorders, the next order, its backorders.
        parts, production = {}, self.browse()
        for one in productions:
            production = one if one in self else production
            parts[production] = parts.get(production, self.browse()) | one
        for production, orders in parts.items():
            rest = orders - production
            for order in rest:
                production._pan_copy_places(order, asked[production], came_out)
            if len(rest) == 1 and any(
                production.workorder_ids.mapped("pan_qty_failed")
            ):
                production._pan_make_again(rest, asked[production])
            elif rest and by_hand and production.state == "confirmed":
                production._pan_share_there(orders, there)
        return productions

    def _pan_copy_places(self, rest, asked, came_out):
        """What Odoo gives a backorder by operation, for what has none: work orders and components that were added."""
        olds = self.workorder_ids.sorted("id")
        copies = dict(zip(olds, rest.workorder_ids.sorted("id"), strict=False))
        if olds.ids != self.workorder_ids.ids and self._pan_has_added():
            # Odoo takes them in the order of the work for what is left, and in the order they were made for whose it is.
            for old, new in copies.items():
                left = max(asked - came_out[old], 0)
                new._pan_set_there(max(rest.product_qty - left, 0))
            rest.workorder_ids._compute_state()
        if self.allow_workorder_dependencies:
            for old in olds - olds.filtered("operation_id"):
                for one in old | old.needed_by_workorder_ids:
                    before = one.blocked_by_workorder_ids & olds
                    copies[one].blocked_by_workorder_ids = [
                        Command.set([copies[w].id for w in before])
                    ]
        moves = zip(
            self.move_raw_ids.filtered(lambda m: not m.additional),
            rest.move_raw_ids.sorted("id"),
            strict=False,
        )
        for old, new in moves:
            if old.product_id == new.product_id and not new.operation_id:
                new.workorder_id = copies.get(old.workorder_id, False)
                if new.workorder_id:
                    # It follows what was made there, not what came out at the end.
                    new.manual_consumption = True

    def _pan_has_added(self):
        group = self.production_group_id.production_ids
        return bool(
            self.env["pan.shop.floor.op"]
            .sudo()
            .search_count(
                [("production_id", "in", group.ids), ("kind", "=", "add_workorder")],
                limit=1,
            )
        )

    def _link_workorders_and_moves(self):
        """With dependencies Odoo only knows those of operations: a work order that was added has its own."""
        orders = self.workorder_ids
        added = orders - orders.filtered("operation_id")
        links = {w: w.blocked_by_workorder_ids for w in orders}
        super()._link_workorders_and_moves()
        if not self.allow_workorder_dependencies:
            return
        for workorder, before in links.items():
            if workorder in added and before or before & added:
                workorder.blocked_by_workorder_ids = [Command.set(before.ids)]

    def _pan_make_again(self, rest, asked):
        """What failed at a later work order has to be made again from the first one on."""
        for old, new in zip(
            self.workorder_ids.sorted("id"),
            rest.workorder_ids.sorted("id"),
            strict=False,
        ):
            failed = sum(old._pan_after().mapped("pan_qty_failed"))
            todo = max(asked - old._pan_qty_out() + failed, 0)
            new._pan_set_there(max(rest.product_qty - todo, 0))
        rest.workorder_ids._compute_state()

    def _pan_share_there(self, orders, there):
        """A backorder with work that is halfway is split in the office: every piece that is there goes to one of the
        parts, the first ones first. Odoo counts from the end for each part, and would have some of them made again."""
        works = self.workorder_ids.sorted("id")
        if not any(there.get(workorder) for workorder in works):
            return
        group = self.production_group_id.production_ids
        if not self.env["pan.shop.floor"]._done_here(group.workorder_ids):
            return
        for place, workorder in enumerate(works):
            left = there[workorder]
            for order in orders:
                part = order.workorder_ids.sorted("id")[place : place + 1]
                qty = min(left, order.product_qty)
                part._pan_set_there(qty)
                left -= qty
        orders.workorder_ids._compute_state()

    def _pan_insert_workorder(self, new, after):
        """Put it after `after` and before what came after that."""
        self.ensure_one()
        orders = self.workorder_ids - new
        waiting = after.needed_by_workorder_ids
        place = orders.ids.index(after.id) + 1 if after else 0
        for number, workorder in enumerate([*orders[:place], new, *orders[place:]]):
            if workorder.sequence != number:
                workorder.sequence = number
        self.invalidate_recordset(["workorder_ids"])
        if self.allow_workorder_dependencies:
            new.blocked_by_workorder_ids = [Command.set(after.ids)]
            for workorder in waiting:
                workorder.blocked_by_workorder_ids = [
                    Command.unlink(after.id),
                    Command.link(new.id),
                ]
        self._link_workorders_and_moves()

    def action_pan_shop_floor(self):
        self.ensure_one()
        return {
            "type": "ir.actions.client",
            "tag": "pan_shop_floor.app",
            "name": self.env._("Shop Floor"),
            "params": {"screen": f"order-mo-{self.id}"},
        }
