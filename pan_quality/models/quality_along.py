# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
"""Checks go along with the goods: to a backorder, a split transfer, a wave. What nobody looked at, or what failed,
never gets on another document without a check there."""

from odoo import api, fields, models


class PanQualityCheck(models.Model):
    _inherit = "pan.quality.check"

    goes_along = fields.Boolean(
        readonly=True,
        copy=False,
        help="It came along with the goods from another document, so it stays whatever the control point asks here.",
    )
    origin_id = fields.Many2one(
        "pan.quality.check",
        "Earlier Check",
        readonly=True,
        copy=False,
        index="btree_not_null",
        ondelete="set null",
    )

    @api.model
    def _protected_fields(self):
        return super()._protected_fields() | {"goes_along", "origin_id"}

    def _is_unsettled(self):
        """Nobody looked at these goods, or they failed and nobody let them through."""
        self.ensure_one()
        if self.replaced_by_id or self.accepted_by_id:
            return False
        return self.state == "none" or (
            self.state == "fail" and bool(self.must_pass or self.failure_location_id)
        )

    def _is_of_one_line(self):
        """Whether it is about one line without a lot. When that line is gone and no plan makes the check again, it is
        about the product: the goods are on another line."""
        self.ensure_one()
        return (
            self.point_id.measure_on == "line"
            and not self.lot_name
            and bool(self.move_line_id or not (self.is_manual or self.goes_along))
        )


class PanQualityDocument(models.AbstractModel):
    _inherit = "pan.quality.document"

    def _pan_take_checks(self, old):
        """Goods of `old` are on this document now."""
        self.ensure_one()
        new, old = self.sudo(), old.sudo()
        checks = old.pan_check_ids.filtered(
            lambda c: old._pan_goes_along(c) and new._pan_has_goods(c, old)
        )
        if not checks:
            return
        new._pan_sync_checks()
        for check in checks:
            if new._pan_plans_again(check):
                continue
            left = check.state == "none" and not old._pan_still_has(check)
            if check in new.pan_check_ids.origin_id:
                if left:
                    check.unlink()
                continue
            values = {**new._pan_along_values(check), "goes_along": True}
            if left:
                check.write(values)
            else:
                again = check.copy(
                    {**values, "is_manual": check.is_manual, "origin_id": check.id}
                )
                again._ask_now()

    def _pan_goes_along(self, check):
        """Whether goods of this check may not go on without one."""
        return check._is_unsettled()

    def _pan_plans_again(self, check):
        """Whether the control point asks it here by itself."""
        point = check.point_id
        if not point or check.is_manual:
            return False
        asks = point.active and (
            point in point._for_operation(self.picking_type_id, self.company_id)
            or self._pan_has_operation(point)
        )
        if asks and point.frequency == "all" and self._pan_is_for(point, check):
            return True
        return any(
            c.point_id == point
            and c.product_id == check.product_id
            and not c.is_manual
            and c.lot_name in (False, check.lot_name)
            for c in self.pan_check_ids
        )

    def _pan_is_for(self, point, check):
        return not check.product_id or point._is_for(check.product_id)

    def _pan_has_operation(self, point):
        return False

    def _pan_along_values(self, check):
        return self._pan_check_link()

    def _pan_has_goods(self, check, old):
        """Whether goods of this check of `old` can be on this document."""
        return True

    def _pan_still_has(self, check):
        """Whether goods of this check are still to be processed on this document."""
        return True


class StockPicking(models.Model):
    _inherit = "stock.picking"

    def _pan_along_values(self, check):
        line = check.move_line_id
        here = self in (line.picking_id, line.move_id.picking_id)
        return {
            **super()._pan_along_values(check),
            "move_line_id": line.id if here else False,
        }

    def _pan_has_goods(self, check, old):
        moves = self.move_ids.filtered(lambda m: m.state != "cancel")
        lines = moves.move_line_ids | self.move_line_ids
        if not check.product_id:
            return bool(moves or lines)
        if check.product_id not in moves.product_id | lines.product_id:
            return False
        if not (check.lot_name or check._is_of_one_line()):
            return True
        mine = lines.filtered(lambda line: line.product_id == check.product_id)
        if check.lot_name:
            here = any(line._pan_lot_name() == check.lot_name for line in mine)
        else:
            # A line without a check of its own was a part of one that has.
            checks = (self | old).pan_check_ids.filtered(
                lambda c: c.point_id == check.point_id and c != check
            )
            here = bool(mine - checks.move_line_id)
        # Not reserved yet: nobody knows what it will be.
        return (
            here
            or not old._pan_still_has(check)
            or any(
                move.product_id == check.product_id
                and move.product_uom.compare(move.quantity, move.product_uom_qty) < 0
                for move in moves
            )
        )

    def _pan_still_has(self, check):
        moves = self.move_ids.filtered(lambda m: m.state not in ("done", "cancel"))
        if not check.product_id:
            return bool(moves)
        if check.lot_name or check._is_of_one_line():
            return bool(
                check._lines()
                & moves.move_line_ids.filtered(lambda x: x.picking_id == self)
            )
        return check.product_id in moves.product_id

    def _pan_give_checks(self, picking_id):
        """Goods of these transfers are on another one now."""
        for old in self:
            self.browse(picking_id)._pan_take_checks(old)


def left(records, vals):
    """The transfers with checks that these moves or lines leave for another one."""
    if not vals.get("picking_id"):
        return records.env["stock.picking"]
    return records.picking_id.filtered(
        lambda p: p.id != vals["picking_id"] and p.sudo().pan_check_ids
    )


class StockMove(models.Model):
    _inherit = "stock.move"

    def write(self, vals):
        old = left(self, vals)
        res = super().write(vals)
        old._pan_give_checks(vals.get("picking_id"))
        return res


class StockMoveLine(models.Model):
    _inherit = "stock.move.line"

    def write(self, vals):
        old = left(self, vals)
        res = super().write(vals)
        old._pan_give_checks(vals.get("picking_id"))
        return res
