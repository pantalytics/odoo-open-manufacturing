# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, models

from .shop_floor import Ask


class PanShopFloor(models.AbstractModel):
    """A backorder of what is halfway: 5 sawn and 3 painted. The 2 that were sawn go on in the backorder, and take what is
    in them along: it is consumed once, with the product it is in."""

    _inherit = "pan.shop.floor"

    @api.model
    def _halfway(self, production):
        """How many came out of each work order, are still good, and did not come out of the last one."""
        orders = production.workorder_ids
        last = orders.filtered(lambda w: w.state != "cancel")[-1:]
        rest = max(production.product_qty - last.qty_produced, 0)
        result = {}
        for place, workorder in enumerate(orders, start=1):
            if workorder == last:
                break
            failed = sum(orders[place:].mapped("pan_qty_failed"))
            qty = workorder._pan_qty_out() - failed - last.qty_produced
            qty = production.product_uom_id.round(min(max(qty, 0), rest))
            if qty:
                result[workorder] = qty
        return result

    @api.model
    def _halfway_moves(self, production):
        """What is in those, or came from them: (move, amount)."""
        moves = production.move_raw_ids | production.move_byproduct_ids
        halfway = self._halfway(production)
        found = []
        for move in moves.filtered(
            lambda m: m.picked and not m.scrap_id and m.state not in ("done", "cancel")
        ):
            place = move.workorder_id or production.workorder_ids.filtered(
                lambda w, m=move: m.operation_id and w.operation_id == m.operation_id
            )
            qty = min(halfway.get(place, 0) * move.unit_factor, move.quantity)
            if place.state == "cancel":
                # Nothing was made there in this order: the last work order booked what it needs.
                made = production.workorder_ids.filtered(lambda w: w.state != "cancel")
                used = made[-1:].qty_produced + made[-1:].pan_qty_failed
                qty = min(qty, move.quantity - used * move.unit_factor)
            qty = move.product_uom.round(qty)
            if qty > 0:
                found.append((move, qty))
        return found

    @api.model
    def _take_along(self, production):
        """Take it out of this order. Gives what was scanned, to put it in the backorder."""
        scanned = []
        for move, qty in self._halfway_moves(production):
            if move.has_tracking == "none":
                move._set_quantity_done(move.product_uom.round(move.quantity - qty))
                move.picked = True
                continue
            # Which piece has which lot is not known: what was scanned last is in what is not finished.
            for line in move.move_line_ids.filtered("picked").sorted("id", True):
                there = line.product_uom_id._compute_quantity(
                    line.quantity, move.product_uom
                )
                part = min(there, qty)
                if move.product_uom.is_zero(part):
                    break
                qty -= part
                if line.lot_id:
                    scanned.append((move, line.lot_id, part))
                if move.product_uom.compare(part, there):
                    line.write(
                        {
                            "quantity": there - part,
                            "product_uom_id": move.product_uom.id,
                        }
                    )
                else:
                    line.unlink()
        return scanned

    @api.model
    def _put_along(self, rest, scanned):
        for move, lot, qty in scanned:
            same = rest.move_raw_ids.filtered(
                lambda m, old=move: (
                    m.product_id == old.product_id
                    and m.operation_id == old.operation_id
                    and m.bom_line_id == old.bom_line_id
                )
            )[:1]
            if same:
                lines = same.move_line_ids.filtered(lambda x, lot=lot: x.lot_id == lot)
                self._use_lot(same, lot, lines, qty)
                same.manual_consumption = True

    @api.model
    def _ask_backorder(self, production, made):
        raise Ask(
            self.env._(
                "%(made)s of %(asked)s made.",
                made=f"{made:g}",
                asked=f"{production.product_qty:g} {production.product_uom_id.name}",
            ),
            [
                {"key": "backorder", "label": self.env._("Create Backorder")},
                {"key": "no_backorder", "label": self.env._("No Backorder")},
            ],
        )
