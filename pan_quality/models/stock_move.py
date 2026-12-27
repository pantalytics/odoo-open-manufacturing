# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, models
from odoo.exceptions import UserError


class StockMove(models.Model):
    _inherit = "stock.move"

    def _action_confirm(self, *args, **kwargs):
        moves = super()._action_confirm(*args, **kwargs)
        moves.picking_id._pan_sync_checks()
        return moves

    def _action_done(self, cancel_backorder=False):
        failed = self._pan_check_quality()._pan_split_failed()
        return super(StockMove, self | failed)._action_done(
            cancel_backorder=cancel_backorder
        )

    def _pan_check_quality(self):
        """The one place every transfer passes, from whatever screen, batch or call."""
        moves = self.filtered(
            lambda m: (
                not m.scrap_id
                and m.state not in ("done", "cancel")
                and m.picked
                and m.quantity > 0
            )
        )
        for document, own in moves._pan_by_document():
            document._pan_guard(own)
        return moves

    def _pan_by_document(self):
        """These moves per transfer or order whose checks they wait for."""
        return [
            (picking, self.filtered(lambda m, picking=picking: m.picking_id == picking))
            for picking in self.picking_id
        ]


class StockMoveLine(models.Model):
    _inherit = "stock.move.line"

    def _pan_lot_name(self):
        self.ensure_one()
        return self.lot_id.name or self.lot_name or False

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        lines._pan_refuse_unchecked()
        return lines

    def write(self, vals):
        """Another product, lot or more of it on a transfer that is done: goods that nobody looked at."""
        late = self.browse()
        if {
            "product_id",
            "lot_id",
            "lot_name",
            "quantity",
            "product_uom_id",
        } & vals.keys():
            late = self.filtered(lambda line: line.state == "done" and line.picking_id)
        before = {
            line.id: (line.product_id, line._pan_lot_name(), line.quantity > 0)
            for line in late
        }
        amounts = {line.id: line.quantity_product_uom for line in late}
        res = super().write(vals)
        late.filtered(
            lambda line: (
                line.quantity > 0
                and before[line.id] != (line.product_id, line._pan_lot_name(), True)
            )
        )._pan_refuse_unchecked()
        late.filtered(
            lambda line: (
                line.product_id.uom_id.compare(
                    line.quantity_product_uom, amounts[line.id]
                )
                > 0
            )
        )._pan_refuse_failed()
        return res

    def _pan_refuse_failed(self):
        """More of what failed, on a transfer that is done."""
        for picking, lines in self.sudo().grouped("picking_id").items():
            moved = picking.move_line_ids.filtered(lambda line: line.state == "done")
            picking._pan_refuse(picking._pan_checks_on(lines, moved))

    def _pan_refuse_unchecked(self):
        """A line added to a transfer that is done moves the goods at once: only what was checked."""
        late = self.filtered(
            lambda line: (
                line.picking_id and line.state == "done" and not line.move_id.scrap_id
            )
        )
        late._pan_refuse_failed()
        for picking in late.picking_id:
            lines = late.filtered(
                lambda line, picking=picking: line.picking_id == picking
            )
            checks = picking.sudo().pan_check_ids
            for point, product, line, lot, extra in picking.sudo()._pan_plan():
                if not product or product not in lines.product_id:
                    continue
                if line and line not in lines.sudo():
                    continue
                if any(
                    known.product_id == product
                    and (not line or known._pan_lot_name() == line._pan_lot_name())
                    for known in picking.sudo().move_line_ids - late.sudo()
                    if known.quantity > 0
                ):
                    continue  # a correction of what was there, and checked, before
                if not point._is_due(picking, product):
                    continue
                if not picking._pan_find_check(
                    checks, point, product, line, lot, extra
                ):
                    raise UserError(
                        self.env._(
                            "%(product)s needs a quality check (%(check)s) and %(document)s is done. "
                            "Use a new transfer.",
                            product=product.display_name,
                            check=point.title,
                            document=picking.name,
                        )
                    )
