# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import models


class MrpProduction(models.Model):
    _inherit = "mrp.production"

    def copy(self, default=None):
        """A backorder is the rest of the same work and keeps its people; a duplicate is new work."""
        copies = super().copy(default)
        copies.workorder_ids.pan_assigned_employee_ids = False
        return copies

    def _split_productions(self, amounts=False, *args, **kwargs):
        """Odoo only looks at what came out of each work order. Here is what it does not know of work on the shop floor;
        any other order goes as Odoo does it."""
        asked = {production: production.product_qty for production in self}
        there = {w: w.qty_reported_from_previous_wo for w in self.workorder_ids}
        by_hand = bool(amounts)
        productions = super()._split_productions(amounts, *args, **kwargs)
        # They come in this order: an order, its backorders, the next order, its backorders.
        parts, production = {}, self.browse()
        for one in productions:
            production = one if one in self else production
            parts[production] = parts.get(production, self.browse()) | one
        for production, orders in parts.items():
            rest = orders - production
            if len(rest) == 1 and any(
                production.workorder_ids.mapped("pan_qty_failed")
            ):
                production._pan_make_again(rest, asked[production])
            elif rest and by_hand and production.state == "confirmed":
                production._pan_share_there(orders, there)
        return productions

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
