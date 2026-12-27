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
        for workorder in orders:
            if workorder == last:
                break
            failed = sum(workorder._pan_after().mapped("pan_qty_failed"))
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
        last = production.workorder_ids.filtered(lambda w: w.state != "cancel")[-1:]
        found = []
        # What was added to this order by hand is not in the backorder, and stays.
        for move in moves.filtered(
            lambda m: (
                m.picked
                and not m.scrap_id
                and not m.additional
                and m.state not in ("done", "cancel")
            )
        ):
            place = move.workorder_id or production.workorder_ids.filtered(
                lambda w, m=move: m.operation_id and w.operation_id == m.operation_id
            )
            qty = min(halfway.get(place, 0) * move.unit_factor, move.quantity)
            if place.state == "cancel":
                # Nothing was made there in this order: a later work order booked what it needs.
                used = last.qty_produced + self._failed_with(move)
                qty = min(qty, move.quantity - used * move.unit_factor)
            qty = move.product_uom.round(qty)
            if qty > 0:
                found.append((move, qty))
        return found

    @api.model
    def _use_up(self, production):
        """No backorder: what came in from the order before and is not finished was used here too. A later work order
        booked only what went through it."""
        last = production.workorder_ids.filtered(lambda w: w.state != "cancel")[-1:]
        for workorder, pieces in self._halfway(production).items():
            if workorder.state != "cancel":
                continue
            moves = production.move_raw_ids | production.move_byproduct_ids
            for move in moves.filtered(
                lambda m, w=workorder: (
                    m.workorder_id == w
                    and m.picked
                    and not m.scrap_id
                    and m.has_tracking == "none"
                    and m.state not in ("done", "cancel")
                )
            ):
                uom, place = move.product_uom, self._place(move)
                booked = place._pan_qty_out() + place.pan_qty_failed
                if uom.compare(move.quantity, uom.round(booked * move.unit_factor)):
                    continue  # somebody said how much
                every = last.qty_produced + self._failed_with(move) + pieces
                move._set_quantity_done(uom.round(every * move.unit_factor))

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
        def alike(moves, move):
            # A kit that is in it twice gives the same component twice.
            return moves.filtered(
                lambda m: (
                    m.product_id == move.product_id
                    and m.operation_id == move.operation_id
                    and m.bom_line_id == move.bom_line_id
                    and not m.additional
                )
            ).sorted("id")

        for move, lot, qty in scanned:
            olds = alike(move.raw_material_production_id.move_raw_ids, move)
            same = alike(rest.move_raw_ids, move)
            same = same[olds.ids.index(move.id) :][:1] if move in olds else same[:0]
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
