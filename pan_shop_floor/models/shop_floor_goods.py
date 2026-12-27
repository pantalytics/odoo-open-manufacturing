# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import Command, api, models

from .shop_floor import Ask, Refused


class PanShopFloor(models.AbstractModel):
    """Components, lots and scrap."""

    _inherit = "pan.shop.floor"

    @api.model
    def _move(self, workorder, op):
        move = self._components(workorder).filtered(lambda m: m.id == op.get("move"))
        if not move:
            raise Refused("gone", self.env._("This component is not there any more."))
        if move.state == "done":
            raise Refused(
                "closed",
                self.env._("%s is consumed already.", move.product_id.display_name),
            )
        return move

    @api.model
    def _op_component(self, workorder, op, employee, age):
        """How much of a component is used, of one lot when it has lots."""
        # What was used can be put right until the order is closed, also when the work is done.
        if self._is_order(workorder):
            self._check_order_open(workorder)
        elif not (workorder.state == "done" and self._is_order_open(workorder)):
            self._check_open(workorder)
        move = self._move(workorder, op)
        qty = move.product_uom.round(self._number(op, "qty"))
        name = move.product_id.display_name
        if move.has_tracking == "none":
            self._check_seen(move.product_uom, op.get("seen"), self._used(move), name)
            move._set_quantity_done(qty)
        else:
            lot = self._component_lot(move, op)
            lines = move.move_line_ids.filtered(lambda x: x.lot_id == lot)
            picked = sum(lines.filtered("picked").mapped("quantity"))
            self._check_seen(
                move.product_uom, op.get("seen"), picked, f"{name} {lot.name}"
            )
            if move.has_tracking == "serial" and qty not in (0, 1):
                raise Refused("number", self.env._("A serial number is one piece."))
            self._take_lot(lot)
            self._check_stock(move, lot, qty, op)
            self._use_lot(move, lot, lines, qty)
        # By hand from now on: a later amount of the order does not change it any more.
        move.manual_consumption = True
        if move.has_tracking == "none":
            # Not with lots: writing it on the move says that every lot Odoo had set aside was used.
            move.picked = True
        if move.additional and move.product_uom.is_zero(self._used(move)):
            self._take_off(move)

    @api.model
    def _scanned(self, move):
        """How much was scanned, in the unit of the move."""
        return sum(
            line.product_uom_id._compute_quantity(line.quantity, move.product_uom)
            for line in move.move_line_ids
            if line.picked and line.lot_id
        )

    @api.model
    def _check_scanned(self, moves, op, answered=None):
        """What has lots was scanned, or somebody says that less was used. Only then it leaves the stock.
        `answered`: the work orders where Done asked this already."""
        moves = moves.filtered(
            lambda m: m.has_tracking != "none" and m.state not in ("done", "cancel")
        )
        for move in moves:
            if move.move_line_ids.filtered(lambda x: x.picked and not x.lot_id):
                raise Refused(
                    "component",
                    self.env._("Choose the lot of %s.", move.product_id.display_name),
                )
        less = moves.filtered(
            lambda m: m.product_uom.compare(self._scanned(m), self._needed(m)) < 0
        )
        for workorder in answered or ():
            less -= self._components(workorder)
        if less and "less" not in self._yes(op):
            raise Ask(
                "\n".join(
                    self.env._(
                        "%(product)s: %(scanned)s of %(needed)s scanned.",
                        product=move.product_id.display_name,
                        scanned=f"{self._scanned(move):g}",
                        needed=f"{self._needed(move):g} {move.product_uom.name}",
                    )
                    for move in less
                ),
                [{"key": "less", "label": self.env._("Less Was Used")}],
            )
        for move in moves:
            move.move_line_ids.filtered(lambda x: not x.picked).unlink()
            move.picked = True

    @api.model
    def _component_lot(self, move, op):
        name = str(op.get("lot") or "").strip()
        if not name:
            raise Refused("lot", self.env._("Enter the lot or serial number."))
        lot = self.env["stock.lot"].search(
            [
                ("name", "=", name),
                ("product_id", "=", move.product_id.id),
                ("company_id", "in", [False, move.company_id.id]),
            ],
            limit=1,
        )
        if lot:
            return lot
        if not move.picking_type_id.use_create_components_lots:
            raise Refused(
                "lot",
                self.env._(
                    "%(product)s has no lot %(lot)s.",
                    product=move.product_id.display_name,
                    lot=name,
                ),
            )
        return self.env["stock.lot"].create(
            {"name": name, "product_id": move.product_id.id}
        )

    @api.model
    def _take_lot(self, lot):
        """Another order can scan the same lot at this moment. A write, though it changes nothing: the second one waits
        and is run again by Odoo with what the first one scanned. Only a lock would let it go on with what it read."""
        lot.flush_recordset()
        self.env.cr.execute("UPDATE stock_lot SET id = id WHERE id = %s", [lot.id])

    @api.model
    def _check_stock(self, move, lot, qty, op):
        if "stock" in self._yes(op) or not move.product_id.is_storable:
            return
        there = sum(
            self.env["stock.quant"]
            ._gather(move.product_id, move.location_id, lot_id=lot)
            .filtered(lambda quant: quant.lot_id == lot)
            .mapped("quantity")
        )
        there = max(there - self._scanned_elsewhere(lot, move), 0)
        there = move.product_id.uom_id._compute_quantity(there, move.product_uom)
        if move.product_uom.compare(qty, there) > 0:
            raise Ask(
                self.env._(
                    "%(there)s of %(lot)s in %(location)s.",
                    there=f"{there:g} {move.product_uom.name}",
                    lot=lot.name,
                    location=move.location_id.display_name,
                ),
                [{"key": "stock", "label": self.env._("Use Anyway")}],
            )

    @api.model
    def _scanned_elsewhere(self, lot, moves):
        """What was scanned for another order is in that one, though it leaves the stock when that is closed."""
        lines = self.env["stock.move.line"].search(
            [
                ("lot_id", "=", lot.id),
                ("location_id", "child_of", moves.location_id.ids),
                ("picked", "=", True),
                ("state", "not in", ("done", "cancel")),
                ("move_id", "not in", moves.ids),
            ]
        )
        return sum(lines.mapped("quantity_product_uom"))

    @api.model
    def _use_lot(self, move, lot, lines, qty):
        uom = move.product_uom
        (lines[1:]).unlink()
        line = lines[:1]
        if uom.is_zero(qty):
            line.unlink()
        elif line:
            line.write({"quantity": qty, "product_uom_id": uom.id, "picked": True})
        else:
            vals = move._prepare_move_line_vals(quantity=0)
            vals.update(quantity=qty, product_uom_id=uom.id, lot_id=lot.id, picked=True)
            line = self.env["stock.move.line"].create(vals)
        # What Odoo had set aside of other lots makes room.
        done = move.move_line_ids.filtered("picked")
        left = max(self._needed(move) - sum(done.mapped("quantity")), 0)
        for other in move.move_line_ids - done:
            if uom.is_zero(left):
                other.unlink()
            elif uom.compare(other.quantity, left) > 0:
                other.quantity = left
                left = 0
            else:
                left -= other.quantity

    # -- what is made --------------------------------------------------------------------------

    @api.model
    def _op_lot(self, workorder, op, employee, age):
        """The lot of what is made; one more serial number, or one less."""
        production = self._order_of(workorder)
        if production.state in ("done", "cancel"):
            if not self._is_order(workorder):
                self._check_open(workorder)
            raise Refused("closed", self.env._("%s is not open.", production.name))
        if production.product_tracking == "none":
            raise Refused("lot", self.env._("This product has no lots."))
        lots = production.lot_producing_ids
        if op.get("generate"):
            return self._generate_lots(production)
        name = str(op.get("name") or "").strip()
        if not name:
            raise Refused("lot", self.env._("Enter the lot or serial number."))
        same = lots.filtered(lambda lot: lot.name == name)
        if op.get("remove"):
            production.lot_producing_ids = [Command.unlink(lot.id) for lot in same]
            self._forget_lots(production, same)
            return None
        if same:
            raise Refused("lot", self.env._("%s is there already.", name))
        lot = self.env["stock.lot"].search(
            [
                ("name", "=", name),
                ("product_id", "=", production.product_id.id),
                ("company_id", "in", [False, production.company_id.id]),
            ],
            limit=1,
        )
        if production.product_tracking == "serial":
            if lot:
                raise Refused("lot", self.env._("%s was used before.", name))
            if len(lots) >= round(production.product_uom_qty):
                raise Refused(
                    "lot", self.env._("There are enough serial numbers already.")
                )
        elif lots and op.get("seen") not in lots.mapped("name"):
            raise Refused(
                "changed",
                self.env._("The lot was changed to %s in the meantime.", lots[:1].name),
            )
        lot = lot or self.env["stock.lot"].create(
            {
                "name": name,
                "product_id": production.product_id.id,
                "company_id": production.company_id.id,
            }
        )
        if production.product_tracking == "lot":
            production.lot_producing_ids = [Command.set(lot.ids)]
        else:
            production.lot_producing_ids = [Command.link(lot.id)]
        return None

    @api.model
    def _forget_lots(self, production, lots):
        """A serial number that was entered by mistake is free again. One that failed, or was used, is not."""
        lots = lots.sudo().filtered(
            lambda lot: (
                production.product_tracking == "serial"
                and lot.create_date >= production.create_date
            )
        )
        for model, field in (
            ("stock.move.line", "lot_id"),
            ("stock.quant", "lot_id"),
            ("mrp.production", "lot_producing_ids"),
        ):
            used = self.env[model].sudo().search([(field, "in", lots.ids)])
            lots -= used[field]
        lots.unlink()

    @api.model
    def _generate_lots(self, production):
        wanted = (
            round(production.product_uom_qty)
            if production.product_tracking == "serial"
            else 1
        )
        for _number in range(min(wanted - len(production.lot_producing_ids), 500)):
            production.lot_producing_ids = [
                Command.create(production._prepare_stock_lot_values())
            ]

    # -- scrap ---------------------------------------------------------------------------------

    @api.model
    def _op_scrap(self, workorder, op, employee, age):
        production = self._order_of(workorder)
        if production.state in ("draft", "cancel"):
            raise Refused("closed", self.env._("%s is not open.", production.name))
        qty = self._number(op, "qty")
        moves = self._components(workorder)
        product = moves.product_id.filtered(lambda p: p.id == op.get("product"))
        if not product:
            raise Refused("gone", self.env._("Choose a component."))
        uom = moves.filtered(lambda m: m.product_id == product)[:1].product_uom
        if uom.is_zero(qty):
            raise Refused("number", self.env._("Enter an amount."))
        lot = self.env["stock.lot"]
        if product.tracking != "none":
            name = str(op.get("lot") or "").strip()
            lot = lot.search(
                [("name", "=", name), ("product_id", "=", product.id)], limit=1
            )
            if not lot:
                raise Refused("lot", self.env._("Enter the lot or serial number."))
            if product.tracking == "serial" and uom.compare(qty, 1):
                raise Refused("number", self.env._("A serial number is one piece."))
        scrap = self.env["stock.scrap"].create(
            {
                "product_id": product.id,
                "product_uom_id": uom.id,
                "scrap_qty": qty,
                "lot_id": lot.id,
                "production_id": production.id,
                "workorder_id": self._workorder_of(workorder).id,
                "location_id": production.location_src_id.id,
                "company_id": production.company_id.id,
            }
        )
        if product.is_storable and not scrap.check_available_qty():
            raise Refused(
                "stock",
                self.env._(
                    "Not enough %(product)s in %(location)s. Count it in Inventory first, then scrap it here.",
                    product=" ".join(filter(None, [product.display_name, lot.name])),
                    location=scrap.location_id.display_name,
                ),
            )
        if lot:
            self._take_lot(lot)
            self._take_out(moves, lot, scrap)
        of_lot = production.move_raw_ids.move_line_ids.filtered(
            lambda x: lot and x.lot_id == lot and x.picked
        )
        done = of_lot.filtered(lambda x: x.state == "done")
        scanned = [(line.move_id, line.quantity) for line in of_lot - done]
        scrap.do_scrap()
        # Odoo takes the whole lot for not used now, and may give it to others. What is left of it is still in the
        # product.
        done.picked = True
        for move, left in scanned:
            lines = move.move_line_ids.filtered(lambda x: x.lot_id == lot)
            self._use_lot(move, lot, lines, left)

    @api.model
    def _take_out(self, moves, lot, scrap):
        """What is scrapped of a lot is not in the product: it was scanned for this order, and is not used now."""
        there = scrap.with_context(
            location=scrap.location_id.id, lot_id=lot.id, strict=True
        ).product_id.qty_available
        scrapped = scrap.product_uom_id._compute_quantity(
            scrap.scrap_qty, scrap.product_id.uom_id
        )
        moves = moves.filtered(lambda m: m.product_id == lot.product_id)
        left = there - scrapped - self._scanned_elsewhere(lot, moves)
        for line in moves.move_line_ids.filtered(
            lambda x: x.lot_id == lot and x.picked and x.state != "done"
        ):
            used = line.product_uom_id._compute_quantity(
                line.quantity, scrap.product_id.uom_id
            )
            if scrap.product_id.uom_id.compare(used, left) <= 0:
                left -= used
            elif scrap.product_id.uom_id.compare(left, 0) > 0:
                line.quantity = scrap.product_id.uom_id._compute_quantity(
                    left, line.product_uom_id
                )
                left = 0
            else:
                line.unlink()
