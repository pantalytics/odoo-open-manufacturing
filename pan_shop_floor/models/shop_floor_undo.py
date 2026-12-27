# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import Command, api, fields, models

from .shop_floor import Refused


class PanShopFloor(models.AbstractModel):
    """Take back Done, as long as the order is open: nothing has left or entered the stock then. What Done changed was
    written down with its tap."""

    _inherit = "pan.shop.floor"

    @api.model
    def _before_done(self, workorder, op):
        production = workorder.production_id
        names = op.get("failed_lots")
        names = {str(name) for name in names} if isinstance(names, list) else ()
        lots = production.lot_producing_ids.filtered(lambda lot: lot.name in names)
        return {
            "state": workorder.state,
            "start": fields.Datetime.to_string(workorder.date_start),
            "finish": fields.Datetime.to_string(workorder.date_finished),
            "qty": workorder.qty_produced,
            "cost": workorder.costs_hour,
            "producing": production.qty_producing,
            "failed_lots": lots.ids if op.get("failed") else [],
            "moves": {
                str(move.id): [move.picked, move.quantity]
                for move in self._moves_of_done(workorder)
            },
        }

    @api.model
    def _moves_of_done(self, workorder):
        production = workorder.production_id
        moves = production.move_raw_ids | production.move_byproduct_ids.filtered(
            "workorder_id"
        )
        return moves.filtered(
            lambda m: (
                m.state not in ("done", "cancel")
                and not m.additional
                and not m.scrap_id
                and self._place(m) == workorder
            )
        )

    @api.model
    def _done_taps(self, workorders):
        """The taps that made these done, the last ones first."""
        taps = self.env["pan.shop.floor.op"].sudo()
        return taps.search(
            [("workorder_id", "in", workorders.ids), ("kind", "=", "done")]
        ).filtered(
            lambda tap: (tap.result or {}).get("ok") and not tap.result.get("undone")
        )

    @api.model
    def _why_no_undo(self, workorder):
        """Why Done stays, as (code, message); nothing when it can be taken back."""
        production = workorder.production_id
        if production.state in ("done", "cancel"):
            return "closed", self.env._("%s is closed already.", production.name)
        if workorder.state != "done":
            return "changed", self.env._("%s is not done.", workorder.name)
        later = workorder._pan_after().filtered(lambda w: w.state == "done")
        if later:
            return "later", self.env._("%s was done after it.", later[-1:].name)
        if not self._done_taps(workorder)[:1].before:
            return "office", self.env._("%s was not done here.", workorder.name)
        return None

    @api.model
    def _op_undo_done(self, workorder, op, employee, age):
        """As if it was not. The time that was worked stays, and nobody's clock runs."""
        why = self._why_no_undo(workorder)
        if why:
            raise Refused(*why)
        tap = self._done_taps(workorder)[:1]
        before = tap.before
        production = workorder.production_id
        made = workorder._pan_qty_out() + workorder.pan_qty_failed
        good = workorder._pan_qty_out()
        moves = {
            m: before["moves"].get(str(m.id)) for m in self._moves_of_done(workorder)
        }
        for move, was in moves.items():
            if was:
                self._undo_move(move, *was, made, good)
        workorder.write({"state": before["state"]})
        workorder.pan_qty_failed = 0
        workorder.costs_hour = before["cost"]
        workorder.qty_produced = before["qty"]
        production.qty_producing = before["producing"]
        self._undo_dates(workorder, before)
        if workorder.state != "progress":
            workorder._compute_state()
        lots = self.env["stock.lot"].browse(before["failed_lots"]).exists()
        production.lot_producing_ids = [Command.link(lot.id) for lot in lots]
        tap.result = {**tap.result, "undone": True}
        self._say(
            production, employee, self.env._("%s: Done was undone", workorder.name)
        )

    @api.model
    def _undo_move(self, move, picked, quantity, made, good):
        uom = move.product_uom
        if move.has_tracking != "none" and move.raw_material_production_id:
            if not move.move_line_ids:
                move.picked = False  # nothing was scanned; Done said that less was used
            return
        if picked and move.manual_consumption:
            return  # somebody said how much, before Done
        every = made if move.raw_material_production_id else good
        # Of an operation that is not made here Done took what fails now too.
        booked = {
            uom.round(every * move.unit_factor),
            uom.round(made * move.unit_factor),
        }
        if all(uom.compare(move.quantity, qty) for qty in booked):
            return  # somebody put it right after Done: that stays
        move._set_quantity_done(quantity)
        move.picked = picked

    @api.model
    def _undo_dates(self, workorder, before):
        """Its place in the planning."""
        workorder = workorder.with_context(bypass_duration_calculation=True)
        if not before["start"] or not before["finish"]:
            workorder.leave_id.unlink()
            workorder.write({"date_start": False, "date_finished": False})
            return
        workorder.write(
            {"date_start": before["start"], "date_finished": before["finish"]}
        )
