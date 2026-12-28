# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models

from .shop_floor_run import UNDO


class PanShopFloor(models.AbstractModel):
    _inherit = "pan.shop.floor"

    @api.model
    def workorder(self, workorder_id, operator=None):
        """One work order, or one order, with everything on its screen."""
        self._check_user()
        workorder = self._work(workorder_id)
        if not workorder:
            return {"id": workorder_id, "gone": True}
        return self._payload(workorder, operator)

    @api.model
    def _payload(self, workorder, operator):
        if self._is_order(workorder):
            return self._order_payload(workorder, operator)
        self = self.with_company(workorder.company_id)
        workorder = workorder.with_company(workorder.company_id)
        employee = self._employee(operator, strict=False)
        production = workorder.production_id
        siblings = production.workorder_ids.filtered(lambda w: w.state != "cancel")
        place = siblings.ids.index(workorder.id) + 1 if workorder in siblings else 0
        running = self._running(workorder)
        waiting = workorder.blocked_by_workorder_ids.filtered(
            lambda w: w.state not in ("done", "cancel")
        )
        return {
            **self._card(workorder),
            **self._who(operator),
            "workcenter": self._center(workorder.workcenter_id, employee),
            "not_allowed": self._why_not_allowed(workorder.workcenter_id, employee),
            **self._production_payload(production),
            "by_order": False,
            "workorders": [
                {"id": w.id, "name": w.name, "state": w.state}
                for w in production.workorder_ids
            ],
            "place": self.env._(
                "%(place)s of %(total)s", place=place, total=len(siblings)
            )
            if len(siblings) > 1
            else "",
            "is_last": workorder == siblings[-1:],
            "waits_for": ", ".join(waiting.mapped("name"))
            if workorder.state == "blocked"
            else "",
            "minutes": workorder.get_duration(),
            "expected": workorder.duration_expected,
            "failed": workorder.pan_qty_failed,
            "running": [
                {**entry, "mine": self._is_own(entry, employee)} for entry in running
            ],
            "mine": any(self._is_own(entry, employee) for entry in running),
            "undo": self._undo_until(workorder, employee),
            "undo_done": workorder.state == "done" and not self._why_no_undo(workorder),
            "elsewhere": self._clocks_of(self._elsewhere(workorder, employee)),
            "steps": self._steps(workorder),
            **self._goods(workorder),
        }

    @api.model
    def _production_payload(self, production):
        """What is the same on the screens of all its work orders."""
        product = production.product_id
        return {
            "production_id": production.id,
            "production_state": production.state,
            "image": f"/web/image/product.product/{product.id}/image_256"
            if product.image_128
            else False,
            "is_open": production.state in ("confirmed", "progress", "to_close"),
            "tracking": production.product_tracking,
            "lots": production.lot_producing_ids.mapped("name"),
            "has_alerts": False,
            "notes": self._notes(production),
            "can_open": production.has_access("write"),
            "digits": self.env["decimal.precision"].precision_get("Product Unit"),
        }

    @api.model
    def _goods(self, work):
        return {
            "can_add_byproduct": self._can_add_byproduct(),
            "components": [self._component(move) for move in self._components(work)],
            "byproducts": [
                {
                    "id": move.id,
                    "product": move.product_id.display_name,
                    "unit": move.product_uom.name,
                    "qty": move.quantity,
                    "tracking": move.has_tracking,
                    "lot": move.move_line_ids.lot_id[:1].name or "",
                    "done": move.state == "done",
                }
                for move in self._byproducts(work)
            ],
        }

    @api.model
    def _is_own(self, entry, employee):
        """Whether this time is of who stands here. With Operators Sign In an employee is the same person at every
        tablet, whatever its user."""
        if self.env.company.pan_shop_floor_sign_in:
            return bool(employee) and entry["employee"] == employee.id
        return entry["user"] == self.env.uid

    @api.model
    def _is_order_open(self, workorder):
        return workorder.production_state in ("confirmed", "progress", "to_close")

    @api.model
    def _undo_until(self, workorder, employee):
        """How many seconds this start can still be undone."""
        starts = self._own_times(workorder, employee).mapped("date_start")
        if not starts:
            return 0
        left = max(starts) + UNDO - fields.Datetime.now()
        return max(int(left.total_seconds()), 0)

    @api.model
    def _components(self, workorder):
        """What this work order consumes, or an order without them."""
        place = self._workorder_of(workorder)
        return self._order_of(workorder).move_raw_ids.filtered(
            lambda m: m.state != "cancel" and not m.scrap_id and self._place(m) == place
        )

    @api.model
    def _used(self, move):
        """What is, or by default will be, consumed."""
        if move.state == "done":
            return move.quantity
        if move.has_tracking != "none" or self._is_by_hand(move):
            return sum(
                line.product_uom_id._compute_quantity(line.quantity, move.product_uom)
                for line in move.move_line_ids
                if line.picked
            )
        return self._needed(move)

    @api.model
    def _is_by_hand(self, move):
        """Somebody said how much. Odoo also picks by itself, what it expects at that moment."""
        return move.picked and move.manual_consumption

    @api.model
    def _is_used(self, move):
        return self._is_by_hand(move) or self._place(move).state == "done"

    @api.model
    def _needed(self, move):
        """For what is made where it is consumed, good or not; before that is known, for what there is to make."""
        if move.state == "done":
            return self._used(move)
        if move.additional:  # all of it, whatever is made
            by_hand = move.has_tracking == "none" and self._is_by_hand(move)
            return self._used(move) if by_hand else move.product_uom_qty
        production = move.raw_material_production_id
        place = self._place(move)
        qty = place.qty_produced + place.pan_qty_failed
        if qty:
            qty += place.qty_reported_from_previous_wo
        else:
            # Not more than came out of the work orders before it.
            before = place.blocked_by_workorder_ids.filtered(
                lambda w: w.state == "done"
            )
            made = [w._pan_qty_out() for w in before]
            asked = production.product_qty
            if not place:
                asked = production.qty_producing or asked
            qty = min([asked, *made])
        return move.product_uom.round(
            max(qty - production.qty_produced, 0) * move.unit_factor
        )

    @api.model
    def _place(self, move):
        """The work order that consumes it, or books it when it is a by-product. What says no operation is at the last
        one, and of an operation that is not made here at the one after it: that is where the pieces come in."""
        orders = (move.raw_material_production_id or move.production_id).workorder_ids
        active = orders.filtered(lambda w: w.state != "cancel")
        own = move.workorder_id
        if own in active:
            return own
        return (own and own._pan_after() & active)[:1] or active[-1:]

    @api.model
    def _failed_with(self, move):
        """How many failed with this component in them: where it is consumed, and after that."""
        place = self._place(move)
        return (
            sum((place | place._pan_after()).mapped("pan_qty_failed")) if place else 0
        )

    @api.model
    def _component(self, move):
        lines = move.move_line_ids.filtered("lot_id")
        return {
            "id": move.id,
            "product_id": move.product_id.id,
            "product": move.product_id.display_name,
            "barcode": move.product_id.barcode or "",
            "unit": move.product_uom.name,
            "needed": self._needed(move),
            "used": self._used(move),
            "picked": move.picked
            and (move.has_tracking != "none" or self._is_used(move)),
            "tracking": move.has_tracking,
            "done": move.state == "done",
            "scrapped": self._scrapped(move),
            "missing": self._availability(move) == {"state": "missing"},
            "lots": [
                {
                    "name": line.lot_id.name,
                    "qty": line.product_uom_id._compute_quantity(
                        line.quantity, move.product_uom
                    ),
                    "picked": line.picked,
                }
                for line in lines
            ],
        }

    @api.model
    def _scrapped(self, move):
        scraps = move.raw_material_production_id.scrap_ids.filtered(
            lambda s: s.product_id == move.product_id and s.state == "done"
        )
        return sum(
            scrap.product_uom_id._compute_quantity(scrap.scrap_qty, move.product_uom)
            for scrap in scraps
        )

    @api.model
    def reasons(self):
        """Why a work center stops."""
        self._check_user()
        losses = self.env["mrp.workcenter.productivity.loss"].search(
            [("loss_type", "in", ("availability", "quality")), ("manual", "=", True)]
        )
        return [{"id": loss.id, "name": loss.name} for loss in losses]
