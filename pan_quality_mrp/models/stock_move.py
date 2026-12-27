# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import models


class StockMove(models.Model):
    _inherit = "stock.move"

    def _pan_by_document(self):
        """What an order produces waits for the checks of the order."""
        orders = [
            (production, self.filtered(lambda m, p=production: m.production_id == p))
            for production in self.production_id
        ]
        return super()._pan_by_document() + orders

    def write(self, vals):
        """What was corrected on a done order, see `_pan_correct_quantity`."""
        amounts = self.env.context.get("pan_amounts") or {}
        if vals.keys() != {"quantity"} or not self or set(self.ids) - amounts.keys():
            return super().write(vals)
        for move in self.with_context(pan_amounts=None):
            if move.quantity != amounts[move.id]:
                move.quantity = amounts[move.id]
        return True

    def _pan_is_subcontract(self):
        """The field is there with mrp_subcontracting, which this module does not need."""
        return "is_subcontract" in self._fields and self.is_subcontract

    def _pan_is_owed(self):
        """What a subcontractor made is there, whatever is wrong with it."""
        return not self._pan_is_subcontract() and super()._pan_is_owed()

    def _pan_went_nowhere(self):
        """What a subcontractor made comes in: that can go back."""
        return not self._pan_is_subcontract() and super()._pan_went_nowhere()

    def _pan_split_to(self, location, lines):
        """The part of a by-product that failed takes its part of the cost share along: together never more."""
        share = self.production_id and self.cost_share
        total = sum(self.move_line_ids.mapped("quantity_product_uom"))
        failed = sum(lines.mapped("quantity_product_uom"))
        new = super()._pan_split_to(location, lines)
        if new and share and total:
            new.cost_share = share * failed / total
            self.cost_share = share - new.cost_share
        return new

    def _pan_failed_move_values(self, location, quantity):
        vals = super()._pan_failed_move_values(location, quantity)
        if self._pan_is_subcontract():
            vals["is_subcontract"] = True
        return vals


class StockMoveLine(models.Model):
    _inherit = "stock.move.line"

    def _pan_split_off(self, quantity):
        # The total stays the same, so the order of a subcontractor has nothing to follow in between.
        self = self.with_context(mrp_subcontracting=True)
        return super()._pan_split_off(quantity)
