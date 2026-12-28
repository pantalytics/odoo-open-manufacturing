# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models
from odoo.tools import html2plaintext, plaintext2html

from .shop_floor import Refused

FOUND = 20
NOTES = 5


class PanShopFloor(models.AbstractModel):
    """What was not planned: a component, a by-product, a work order, another work center, a note.

    What is added is `additional`, as Odoo calls it: it is all used, or made, in this order and never in its backorder."""

    _inherit = "pan.shop.floor"

    # -- to choose from ------------------------------------------------------------------------

    @api.model
    def products(self, key, search, byproduct=False):
        """Products to add to an order: the one with this barcode, or those with this name."""
        self._check_user()
        work = self._work(key)
        search = str(search or "").strip()
        if not work or not search:
            return []
        production = self._order_of(work)
        self = self.with_company(production.company_id)
        domain = self._product_domain(production)
        Product = self.env["product.product"]
        found = Product.search([*domain, ("barcode", "=", search)], limit=1)
        if not found:
            ids = [i for i, _name in Product.name_search(search, domain, limit=FOUND)]
            found = Product.browse(ids)
        return [
            {
                "id": product.id,
                "name": product.display_name,
                "unit": product.uom_id.name,
                "tracking": product.tracking,
                "lots": self._lots_there(product, production) if not byproduct else [],
            }
            for product in found
        ]

    @api.model
    def _product_domain(self, production):
        return [
            ("type", "=", "consu"),
            ("id", "!=", production.product_id.id),
            ("company_id", "in", [False, production.company_id.id]),
        ]

    @api.model
    def _lots_there(self, product, production):
        if product.tracking == "none":
            return []
        quants = self.env["stock.quant"]._gather(product, production.location_src_id)
        lots = {}
        for quant in quants.filtered(lambda q: q.lot_id and q.quantity > 0):
            lots[quant.lot_id.name] = lots.get(quant.lot_id.name, 0) + quant.quantity
        return [
            {"name": name, "qty": qty, "picked": False}
            for name, qty in list(lots.items())[:FOUND]
        ]

    @api.model
    def places(self, key):
        """The work centers an order can go to."""
        self._check_user()
        work = self._work(key)
        if not work:
            return []
        centers = self.env["mrp.workcenter"].search(
            self._place_domain(self._order_of(work))
        )
        return [
            {
                "id": center.id,
                "name": center.name,
                "blocked": center.working_state == "blocked",
            }
            for center in centers
        ]

    @api.model
    def _place_domain(self, production):
        return [("company_id", "in", [False, production.company_id.id])]

    @api.model
    def _to_center(self, production, center_id):
        center = self._readable("mrp.workcenter", center_id)
        if not center.filtered_domain(self._place_domain(production)).active:
            raise Refused("gone", self.env._("Choose a work center."))
        return center

    @api.model
    def _to_add(self, production, op):
        """The product of a tap that adds one, and how much."""
        product = self._readable("product.product", op.get("product"))
        if not product.filtered_domain(self._product_domain(production)):
            raise Refused("gone", self.env._("Choose a product."))
        qty = product.uom_id.round(self._number(op, "qty"))
        if product.uom_id.is_zero(qty):
            raise Refused("number", self.env._("Enter an amount."))
        if product.tracking == "serial" and qty != 1:
            raise Refused("number", self.env._("A serial number is one piece."))
        return product, qty

    # -- components and by-products ------------------------------------------------------------

    @api.model
    def _op_add_component(self, workorder, op, employee, age):
        """Used here, beside what was planned. It leaves the stock when the order is closed."""
        production = self._order_of(workorder)
        self._check_order_open(production)
        product, qty = self._to_add(production, op)
        self._check_may_differ(production)
        vals = production._get_move_raw_values(product, qty, product.uom_id)
        move = self.env["stock.move"].create({**vals, "additional": True})
        # Not one line with what was planned of it: that one follows the amount that is made. A kit becomes its parts.
        moves = move._action_confirm(merge=False)
        moves.picked = False
        moves.manual_consumption = True
        moves.workorder_id = self._workorder_of(workorder)
        for one in moves.filtered(lambda m: m.has_tracking == "none"):
            one._set_quantity_done(one.product_uom_qty)
            one.picked = True
        if product.tracking != "none":
            lot = self._component_lot(moves, op)
            self._take_lot(lot)
            self._check_stock(moves, lot, qty, op)
            lines = moves.move_line_ids.filtered(lambda x: x.lot_id == lot)
            self._use_lot(moves, lot, lines, qty)

    @api.model
    def _workorder_of(self, work):
        return self.env["mrp.workorder"] if self._is_order(work) else work

    @api.model
    def _can_add_byproduct(self):
        return self.env.user.has_group("mrp.group_mrp_byproducts")

    @api.model
    def _op_add_byproduct(self, workorder, op, employee, age):
        """It came out beside the product, and goes into stock when the order is closed."""
        production = self._order_of(workorder)
        self._check_order_open(production)
        if not self._can_add_byproduct():
            raise Refused("byproduct", self.env._("By-products are off."))
        product, qty = self._to_add(production, op)
        if product.is_kits:
            raise Refused("product", self.env._("%s is a kit.", product.display_name))
        lot = self._byproduct_lot(production, product, op)
        vals = production._get_move_finished_values(product.id, qty, product.uom_id.id)
        vals.update(additional=True, move_dest_ids=[])
        move = self.env["stock.move"].create(vals)._action_confirm(merge=False)
        move.workorder_id = self._workorder_of(workorder)
        self._set_byproduct(move, lot, qty)

    @api.model
    def _set_byproduct(self, move, lot, qty):
        if lot:
            lines = move.move_line_ids.filtered(lambda x: x.lot_id == lot)
            (move.move_line_ids - lines).unlink()  # Odoo's own, without a lot
            self._use_lot(move, lot, lines, qty)
        else:
            move._set_quantity_done(qty)
        move.picked = True

    @api.model
    def _byproduct_lot(self, production, product, op):
        Lot = self.env["stock.lot"]
        if product.tracking == "none":
            return Lot
        name = str(op.get("lot") or "").strip()
        if not name:
            raise Refused("lot", self.env._("Enter the lot or serial number."))
        lot = Lot.search(
            [
                ("name", "=", name),
                ("product_id", "=", product.id),
                ("company_id", "in", [False, production.company_id.id]),
            ],
            limit=1,
        )
        if lot and product.tracking == "serial":
            raise Refused("lot", self.env._("%s was used before.", name))
        return lot or Lot.create(
            {
                "name": name,
                "product_id": product.id,
                "company_id": production.company_id.id,
            }
        )

    @api.model
    def _take_off(self, move):
        """It was added by mistake. Odoo would cancel the order with its only component."""
        production = move.production_id
        lots = move.move_line_ids.lot_id if production else self.env["stock.lot"]
        move = move.with_context(skip_mo_check=True)
        move._action_cancel()
        move.unlink()
        self._forget_lots(production, lots)

    @api.model
    def _byproducts(self, work):
        """Those that were added here."""
        return self._order_of(work).move_byproduct_ids.filtered(
            lambda m: (
                m.additional
                and m.state != "cancel"
                and self._place(m) == self._workorder_of(work)
            )
        )

    @api.model
    def _op_byproduct(self, workorder, op, employee, age):
        """Put right how much came out. Nothing: it was a mistake."""
        self._check_order_open(self._order_of(workorder))
        move = self._byproducts(workorder).filtered(lambda m: m.id == op.get("move"))
        if not move:
            raise Refused("gone", self.env._("This by-product is not there any more."))
        qty = move.product_uom.round(self._number(op, "qty"))
        self._check_seen(
            move.product_uom, op.get("seen"), move.quantity, move.product_id.name
        )
        if move.has_tracking == "serial" and qty not in (0, 1):
            raise Refused("number", self.env._("A serial number is one piece."))
        if move.product_uom.is_zero(qty):
            self._take_off(move)
        else:
            self._set_byproduct(move, move.move_line_ids.lot_id[:1], qty)

    # -- work orders ---------------------------------------------------------------------------

    @api.model
    def _op_add_workorder(self, workorder, op, employee, age):
        """One more work order, after the one that was chosen."""
        production = self._order_of(workorder)
        self._check_order_open(production)
        name = str(op.get("name") or "").strip()[:100]
        if not name:
            raise Refused("title", self.env._("Enter a name."))
        center = self._to_center(production, op.get("workcenter"))
        orders = production.workorder_ids
        after = orders.filtered(lambda w: w.id == op.get("after"))
        if orders and not after:
            raise Refused("gone", self.env._("Choose the work order before it."))
        later = after._pan_after() if after else after
        there = max(later.mapped("qty_reported_from_previous_wo"), default=0)
        started = later.filtered(
            lambda w: w.state in ("progress", "done") or w.qty_produced
        )
        if production.product_uom_id.compare(there, production.product_qty) >= 0:
            started |= later[-1:]
        if started:
            raise Refused(
                "changed",
                self.env._("%s was started already.", started[:1].name),
            )
        self._fix_places(production)
        vals = {
            "name": name,
            "production_id": production.id,
            "workcenter_id": center.id,
            "sequence": after.sequence,
        }
        if op.get("minutes"):
            vals["duration_expected"] = self._number(op, "minutes")
        new = orders.with_context(skip_confirm=True).create(vals)
        production._pan_insert_workorder(new, after)
        # Pieces of an order before this one that went past it do not come back.
        new._pan_set_there(there)
        if production.is_planned:
            start = max(
                after.date_finished or fields.Datetime.now(), fields.Datetime.now()
            )
            new.write(
                {
                    "date_start": start,
                    "date_finished": new._calculate_date_finished(start),
                }
            )
        self._say(
            production,
            employee,
            self.env._(
                "%(workorder)s added at %(workcenter)s",
                workorder=name,
                workcenter=center.name,
            ),
        )

    @api.model
    def _fix_places(self, production):
        """A component that says no operation is used at the last work order. It stays there when one comes after it."""
        for move in production.move_raw_ids.filtered(
            lambda m: (
                not m.workorder_id
                and not m.scrap_id
                and m.state not in ("done", "cancel")
            )
        ):
            place = self._place(move)
            if not place:
                continue
            if (
                place.state != "done"
                and move.has_tracking == "none"
                and not self._is_by_hand(move)
            ):
                move.picked = False  # Odoo's own, at Start
            # As Odoo has it for a component with an operation: the amount of a later work order does not change it.
            move.write({"workorder_id": place.id, "manual_consumption": True})

    @api.model
    def _op_move(self, workorder, op, employee, age):
        """To another work center. Time that runs stops: it was spent at this one."""
        self._check_open(workorder, blocked=False)
        old = workorder.workcenter_id
        new = self._to_center(workorder.production_id, op.get("to"))
        if new == old:
            return
        if new.working_state == "blocked":
            raise Refused("blocked", self.env._("%s is blocked.", new.name))
        times = self._open_times(workorder)
        if times:
            self._close_times(times, employee, age)
        workorder.workcenter_id = new
        self._say(
            workorder.production_id,
            employee,
            self.env._(
                "%(workorder)s: from %(old)s to %(new)s",
                workorder=workorder.name,
                old=old.name,
                new=new.name,
            ),
        )

    # -- notes ---------------------------------------------------------------------------------

    @api.model
    def _say(self, production, employee, text, **kwargs):
        """In the log of the order, by who stands at the tablet."""
        if self.env.company.pan_shop_floor_sign_in and employee:
            text = f"{employee.name}: {text}"
        production.message_post(body=plaintext2html(text), **kwargs)

    @api.model
    def _op_note(self, workorder, op, employee, age):
        text = str(op.get("text") or "").strip()[:5000]
        if not text:
            raise Refused("title", self.env._("Enter a note."))
        self._say(
            self._order_of(workorder),
            employee,
            text,
            message_type="comment",
            subtype_xmlid="mail.mt_note",
        )

    @api.model
    def _notes(self, production):
        """What people wrote on the order, here or in the office: every work order shows it."""
        messages = self.env["mail.message"].search(
            [
                ("model", "=", production._name),
                ("res_id", "=", production.id),
                ("message_type", "=", "comment"),
            ],
            order="id desc",
            limit=NOTES,
        )
        notes = [
            {
                "id": message.id,
                "by": message.author_id.sudo().name or "",
                "at": fields.Datetime.to_string(message.date),
                "text": html2plaintext(message.body or "").strip(),
            }
            for message in messages
        ]
        return [note for note in notes if note["text"]]
