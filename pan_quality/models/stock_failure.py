# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import fields, models


class StockMoveLine(models.Model):
    _inherit = "stock.move.line"

    pan_failed_check_id = fields.Many2one(
        "pan.quality.check",
        "Failed Quality Check",
        readonly=True,
        copy=False,
        index="btree_not_null",
        ondelete="set null",
        help="Because of this check the line goes to a failure location.",
    )
    pan_planned_dest_id = fields.Many2one(
        "stock.location", "Planned Location", readonly=True, copy=False
    )
    pan_planned_package_id = fields.Many2one(
        "stock.package", "Planned Package", readonly=True, copy=False
    )

    pan_split_from_id = fields.Many2one(
        "stock.move.line",
        "Split From",
        readonly=True,
        copy=False,
        index="btree_not_null",
        ondelete="set null",
        help="The line this part was taken from. What was checked on that line was checked on this one.",
    )

    def _pan_split_off(self, quantity):
        """A new line for this quantity, in the unit of the product, that this line has less."""
        self.ensure_one()
        unit = self.product_id.uom_id
        picked = self.picked
        # First less here, so that what is reserved is free for the new line.
        self._pan_keep(self.quantity_product_uom - quantity)
        return self.copy(
            {
                "move_id": self.move_id.id,
                "quantity": quantity,
                "product_uom_id": unit.id,
                "picked": picked,
                "pan_split_from_id": (self.pan_split_from_id or self).id,
            }
        )

    def _pan_keep(self, quantity):
        """Only this many of it, in the unit of the product: a part of a dozen is no round number of dozens."""
        unit = self.product_id.uom_id
        rest = {"quantity": unit.round(quantity)}
        if self.product_uom_id != unit:
            rest["product_uom_id"] = unit.id
        self.write(rest)

    def _pan_fail(self, check):
        for line in self:
            line.write(
                {
                    "pan_failed_check_id": check.id,
                    "pan_planned_dest_id": line.location_dest_id.id,
                    "location_dest_id": check.failure_location_id.id,
                }
            )

    def _pan_unpack(self):
        """A package goes to one place: what failed leaves it when the rest of it goes elsewhere."""
        for line in self.filtered("result_package_id"):
            package = line.result_package_id
            others = line.picking_id.move_line_ids - line
            if any(
                other.result_package_id == package
                and other.quantity > 0
                and other.location_dest_id != line.location_dest_id
                for other in others
            ):
                line.write(
                    {"pan_planned_package_id": package.id, "result_package_id": False}
                )

    def _pan_take_back(self):
        """To where it was planned."""
        for line in self:
            vals = {
                "pan_failed_check_id": False,
                "pan_planned_dest_id": False,
                "pan_planned_package_id": False,
            }
            sent_to = line.pan_failed_check_id.failure_location_id
            if line.pan_planned_dest_id and line.location_dest_id == sent_to:
                vals["location_dest_id"] = line.pan_planned_dest_id.id
            if line.pan_planned_package_id and not line.result_package_id:
                vals["result_package_id"] = line.pan_planned_package_id.id
            line.write(vals)


class StockMove(models.Model):
    _inherit = "stock.move"

    def _pan_count_in_pieces(self):
        """The same, in the unit of the product, before a part of it is processed."""
        for move in self:
            unit = move.product_id.uom_id
            if move.product_uom != unit:
                wanted = move.product_uom._compute_quantity(move.product_uom_qty, unit)
                move.with_context(do_not_unreserve=True).write(
                    {"product_uom": unit.id, "product_uom_qty": wanted}
                )

    def _pan_split_failed(self):
        """What failed gets a move of its own right before it is done. What follows on a move (the next transfer,
        what was delivered, what was ordered) looks at where the move goes, not at its lines."""
        moves = self.browse()
        for move in self:
            failed = move.move_line_ids.filtered(
                lambda line: line.pan_failed_check_id and line.picked
            )
            for location, lines in failed.grouped("location_dest_id").items():
                if location != move.location_dest_id:
                    moves |= move._pan_split_to(location, lines)
        return moves

    def _pan_split_to(self, location, lines):
        self.ensure_one()
        unit = self.product_id.uom_id
        quantity = sum(lines.mapped("quantity_product_uom"))
        wanted = self.product_uom._compute_quantity(
            self.product_uom_qty, unit, round=False
        )
        owed = self._pan_is_owed()
        if (
            not owed
            and lines == self.move_line_ids
            and unit.compare(quantity, wanted) >= 0
        ):
            return self._pan_redirect(location, lines)
        left = {} if owed else {"product_uom_qty": max(wanted - quantity, 0)}
        if self.product_uom != unit:
            # A part of a dozen is no round number of dozens: what is left of it is counted in pieces from here on.
            left = {"product_uom": unit.id, "product_uom_qty": wanted, **left}
        if left:
            digits = self.env["decimal.precision"].precision_get("Product Unit")
            left["product_uom_qty"] = round(left["product_uom_qty"], digits)
            self.with_context(do_not_unreserve=True).write(left)
        vals = self._pan_failed_move_values(location, quantity)
        if owed and "to_refund" in self._fields:
            # A field of stock_account. It never left, so it is no return: that would be taken off what was ordered.
            vals["to_refund"] = False
        new = self.create(self.copy_data(vals))
        lines.write({"move_id": new.id})
        new.write({"state": "assigned", "picked": True})
        self._recompute_state()
        if not self.move_line_ids:
            self.picked = False
        return new

    def _pan_failed_move_values(self, location, quantity):
        return {
            **self._prepare_move_split_vals(quantity),
            "product_uom": self.product_id.uom_id.id,
            "product_uom_qty": quantity,
            "location_dest_id": location.id,
            "location_final_id": location.id,
            "move_dest_ids": [],
            "picking_id": self.picking_id.id,
        }

    def _pan_redirect(self, location, lines):
        """All of it failed, so nothing of it goes on."""
        for following in self.move_dest_ids:
            following._break_mto_link(self)
        self.write({"location_dest_id": location.id, "location_final_id": location.id})
        # Not to a shelf that a putaway rule chooses.
        lines.location_dest_id = location
        return self.browse()

    def _pan_went_nowhere(self):
        """What failed while it was in stock already: it is only on another shelf, so there is nothing to return."""
        lines = self.move_line_ids
        return (
            bool(lines)
            and all(line.pan_failed_check_id for line in lines)
            and self.location_id.usage == "internal"
        )

    def _skip_push(self):
        """What failed stays where it is put, also below a location that sends everything on."""
        lines = self.move_line_ids
        return (
            bool(lines) and all(line.pan_failed_check_id for line in lines)
        ) or super()._skip_push()

    def _pan_is_owed(self):
        """Whether somebody still waits for what failed: it stays on the demand, and so on the backorder. What came in
        or was made is there, and only goes to another place."""
        stays = ("internal", "transit")
        dest = self.location_dest_id
        if dest.usage not in stays or dest._is_outgoing():
            return True
        if self.location_id.usage not in stays:
            return False
        if self.sudo().move_dest_ids.filtered(
            lambda m: m.state not in ("done", "cancel")
        ):
            return True
        # The transfer after a pick or a pack is only made when this one is done. Until then the final location says
        # that a customer or another warehouse waits.
        final = self.location_final_id or dest
        return final.usage not in ("internal", self.location_id.usage)
