# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import math

from odoo import api, fields, models
from odoo.exceptions import UserError


class PanQualityCheck(models.Model):
    """Where the goods of a failed check go: all of them, or the part that failed.

    Which move lines go there is worked out again every time, also right before the goods move: lines are added, split
    and changed until then.
    """

    _inherit = "pan.quality.check"

    failed_qty = fields.Float(
        "Failed Quantity",
        digits="Product Unit",
        readonly=True,
        copy=False,
        help="How many go to the failure location. Zero is all of it.",
    )
    failed_lots = fields.Json(
        copy=False, help="The same per lot or serial number: {name: quantity}."
    )
    failed_text = fields.Char("Failed Goods", compute="_compute_failed_text")

    @api.model
    def _protected_fields(self):
        return super()._protected_fields() | {"failed_qty", "failed_lots"}

    @api.depends("failed_qty", "failed_lots", "product_id")
    def _compute_failed_text(self):
        for check in self:
            product = check.sudo()._failed_product()
            parts = [
                name
                if product.tracking == "serial"
                else f"{name}: {self._number_text(quantity)}"
                for name, quantity in (check.failed_lots or {}).items()
            ]
            if not parts and check.failed_qty:
                parts = [
                    f"{self._number_text(check.failed_qty)} {product.uom_id.name or ''}"
                ]
            check.failed_text = ", ".join(parts)

    # -- how many ------------------------------------------------------------------------------

    def _failed_product(self):
        """A part can fail of one product only."""
        products = self.product_id or self._lines().product_id
        return products if len(products) == 1 else products.browse()

    def _open_lines(self):
        return self._lines().filtered(
            lambda line: line.state not in ("done", "cancel") and line.quantity > 0
        )

    def _failed_from(self):
        """What can fail, in the unit of the product: {lot name, or False: quantity}."""
        there = {}
        for line in self._open_lines():
            name = line._pan_lot_name()
            there[name] = there.get(name, 0) + line.quantity_product_uom
        return there

    def _read_failed(self, quantity=0, lots=None):
        """What somebody says that failed, checked: (quantity, lots). Nothing said is all of it."""
        if not quantity and not lots:
            return 0, False
        check = self.sudo()
        product = check._failed_product()
        unit = product.uom_id
        if not product:
            raise UserError(
                self.env._(
                    "%s is about more than one product: only all of it can fail.",
                    check.display_name,
                )
            )
        there = check._failed_from()
        if not lots:
            total = sum(there.values())
            quantity = self._read_quantity(quantity, total, product)
            if unit.compare(quantity, total) == 0:
                return 0, False
            if product.tracking == "none":
                return quantity, False
            if len(there) > 1:
                raise UserError(
                    self.env._("%s: choose the lots or serial numbers.", self.title)
                )
            lots = dict.fromkeys(there, quantity)
        if False in there:
            raise UserError(
                self.env._(
                    "%s: enter the lot or serial number first.", product.display_name
                )
            )
        if not isinstance(lots, dict):
            raise UserError(self.env._("%s: enter the quantity.", self.title))
        lots = {
            name: self._read_quantity(value, there.get(name, 0), product)
            for name, value in lots.items()
        }
        return sum(lots.values()), lots

    def _read_quantity(self, quantity, most, product):
        unit = product.uom_id
        if (
            isinstance(quantity, bool)
            or not isinstance(quantity, int | float)
            or not math.isfinite(quantity)
            or unit.compare(quantity, 0) <= 0
        ):
            raise UserError(self.env._("%s: enter the quantity.", self.title))
        if unit.compare(quantity, most) > 0:
            raise UserError(
                self.env._(
                    "%(product)s: no more than %(most)s can fail.",
                    product=product.display_name,
                    most=f"{self._number_text(most)} {unit.name}",
                )
            )
        return unit.round(quantity)

    # -- where to ------------------------------------------------------------------------------

    def _set_failure_location(self, location, quantity=0, lots=None):
        """The goods of this failed check, or a part of them, go somewhere else than planned."""
        self.ensure_one()
        self._check_may_answer()
        check = self.sudo()
        if check.state != "fail" or check.replaced_by_id:
            raise UserError(self.env._("%s did not fail.", check.display_name))
        if location not in check.point_id.failure_location_ids:
            raise UserError(
                self.env._(
                    "%s is not a failure location of this control point.",
                    location.sudo().display_name,
                )
            )
        quantity, lots = self._read_failed(quantity, lots)
        checks = check._document().sudo().pan_check_ids if check._document() else check
        checks._sent_lines()._pan_take_back()
        check.write(
            {
                "failure_location_id": location.id,
                "failed_qty": quantity,
                "failed_lots": lots,
                # Who first processed the good ones now says where the others go.
                "good_qty": 0,
            }
        )
        checks._send_to_failure_location()

    def _sent_lines(self):
        """The lines that go to a failure location because of these checks."""
        if not self.ids:
            return self.env["stock.move.line"].sudo()
        return (
            self.env["stock.move.line"]
            .sudo()
            .search(
                [
                    ("pan_failed_check_id", "in", self.ids),
                    ("state", "not in", ("done", "cancel")),
                ]
            )
        )

    def _send_to_failure_location(self, moving=None):
        """Work out which lines go to a failure location. `moving`: the lines that are done now."""
        known = {check: check._sent_lines() for check in self if check.failed_qty}
        self._sent_lines()._pan_take_back()
        sent = self.env["stock.move.line"].sudo()
        # A part that is named goes before a check of which all failed.
        for check in self.sudo().sorted(lambda c: (not c.failed_qty, c.id)):
            if (
                check.state != "fail"
                or not check.failure_location_id
                or check.replaced_by_id
            ):
                continue
            lines = check._open_lines()
            if moving is not None:
                check._refuse_other_lots(lines)
            lines = lines.filtered(lambda line: not line.pan_failed_check_id)
            if moving is not None:
                lines &= moving.sudo()
            # What was split off before goes first, so that nothing is split twice.
            sent |= check._send((lines & known.get(check, lines)) | lines)
        sent._pan_unpack()

    def _refuse_other_lots(self, lines):
        """The lot that failed is not here any more under that name: nobody knows what failed."""
        product = self._failed_product()
        lines = lines.filtered(lambda line: line.product_id == product)
        if not lines or not self.failed_qty or product.tracking == "none":
            return
        names = {line._pan_lot_name() for line in lines}
        if not self.failed_lots or self.failed_lots.keys() - names:
            raise UserError(
                self.env._(
                    "%s: the lots or serial numbers have changed. Check again.",
                    self.display_name,
                )
            )

    def _send(self, lines):
        """Send all of these lines, or as many as failed. Gives the lines that go."""
        if not self.failed_qty:
            lines._pan_fail(self)
            return lines
        product = self._failed_product()
        lines = lines.filtered(lambda line: line.product_id == product)
        unit, sent = product.uom_id, lines.browse()
        for name, left in (self.failed_lots or {None: self.failed_qty}).items():
            for line in lines - sent:
                if unit.compare(left, 0) <= 0:
                    break
                if name is not None and line._pan_lot_name() != name:
                    continue
                if unit.compare(line.quantity_product_uom, left) > 0:
                    line = line._pan_split_off(left)
                left -= line.quantity_product_uom
                sent |= line
        sent._pan_fail(self)
        return sent
