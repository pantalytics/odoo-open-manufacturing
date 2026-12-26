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
            self._check_stock(move, lot, qty, op)
            self._use_lot(move, lot, lines, qty)
        # By hand from now on: a later amount of the order does not change it any more.
        move.write(
            {
                "manual_consumption": True,
                "picked": bool(move.move_line_ids.filtered("picked"))
                or move.has_tracking == "none",
            }
        )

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
    def _check_stock(self, move, lot, qty, op):
        if "stock" in self._yes(op) or not move.product_id.is_storable:
            return
        there = sum(
            self.env["stock.quant"]
            ._gather(move.product_id, move.location_id, lot_id=lot)
            .filtered(lambda quant: quant.lot_id == lot)
            .mapped("quantity")
        )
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
        production = workorder.production_id
        if production.state in ("done", "cancel"):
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
        production = workorder.production_id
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
        scrap = self.env["stock.scrap"].create(
            {
                "product_id": product.id,
                "product_uom_id": uom.id,
                "scrap_qty": qty,
                "lot_id": lot.id,
                "production_id": production.id,
                "workorder_id": workorder.id,
                "location_id": production.location_src_id.id,
                "company_id": production.company_id.id,
            }
        )
        if not scrap.check_available_qty() and "stock" not in self._yes(op):
            raise Ask(
                self.env._(
                    "Not enough %(product)s in %(location)s.",
                    product=product.display_name,
                    location=scrap.location_id.display_name,
                ),
                [{"key": "stock", "label": self.env._("Scrap Anyway")}],
            )
        scrap.do_scrap()
