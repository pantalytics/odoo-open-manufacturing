# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import re

from odoo import api, fields, models

from .shop_floor import LIMIT, WIDE, Ask, Refused

KEY = re.compile(r"mo-(\d{1,9})")
OPEN = ("confirmed", "progress", "to_close")


class PanShopFloor(models.AbstractModel):
    """Whole manufacturing orders. One without work orders is registered and closed as a work order is, by the same
    methods. On the screen its number is `mo-12`; that of a work order is `12`."""

    _inherit = "pan.shop.floor"

    @api.model
    def _work(self, key):
        """What a tap is on: a work order, or an order as a whole."""
        found = KEY.fullmatch(key) if isinstance(key, str) else None
        if not found:
            return self._readable("mrp.workorder", key)
        production = self._readable("mrp.production", int(found[1]))
        # What a subcontractor makes is not made here.
        return production.filtered(lambda p: p.bom_id.type != "subcontract")

    @api.model
    def _is_order(self, work):
        return work._name == "mrp.production"

    @api.model
    def _order_of(self, work):
        return work if self._is_order(work) else work.production_id

    @api.model
    def _active(self, production):
        return production.workorder_ids.filtered(lambda w: w.state != "cancel")

    @api.model
    def _order_kinds(self):
        """The taps on an order as a whole."""
        return {
            "component",
            "lot",
            "scrap",
            "close",
            "note",
            "add_component",
            "add_workorder",
            "add_byproduct",
            "byproduct",
        }

    @api.model
    def _check_order_tap(self, production, kind):
        if kind not in self._order_kinds():
            raise Refused("unknown", self.env._("Unknown action."))
        if self._active(production) and kind not in ("note", "add_workorder"):
            # Somebody added a work order in the meantime: the components are there now.
            raise Refused(
                "changed", self.env._("%s goes by its work orders.", production.name)
            )

    # -- lists ---------------------------------------------------------------------------------

    @api.model
    def _open_domain(self):
        return [
            ("company_id", "in", self.env.companies.ids),
            ("state", "in", OPEN),
            "|",
            ("bom_id", "=", False),
            ("bom_id.type", "!=", "subcontract"),
        ]

    @api.model
    def all_orders(self, operator=None, search=None, available=False):
        """Every open manufacturing order, with or without work orders. What was started first."""
        self._check_user()
        search = str(search or "").strip()
        domain = self._open_domain()
        if search:
            domain += [
                "|",
                "|",
                "|",
                ("name", "ilike", search),
                ("product_id", "ilike", search),
                ("product_id.barcode", "=", search),
                ("workorder_ids", "any", [("barcode", "=", search)]),
            ]
        Production = found = self.env["mrp.production"]
        limit = WIDE if available else LIMIT
        for states in (("progress", "to_close"), ("confirmed",)):
            found |= Production.search(
                [*domain, ("state", "in", states)],
                order="priority desc, date_start, id",
                limit=limit + 1 - len(found),
            )
        if available:
            found = found.filtered(lambda p: self._is_available(p.move_raw_ids))
        return {
            **self._who(operator),
            "sign_in": bool(self._companies_with_sign_in()),
            "orders": [self._order_card(production) for production in found[:LIMIT]],
            "more": len(found) > LIMIT,
        }

    @api.model
    def look_up(self, code):
        """What a scanned code is: a work order, an order, or the product of the only open order of it."""
        self._check_user()
        code = str(code or "").strip()
        if not code:
            return False
        workorder = self.env["mrp.workorder"].search(
            [("barcode", "=", code), ("production_id", "any", self._open_domain())],
            limit=2,
        )
        if len(workorder) == 1:
            return workorder.id
        for field in ("name", "product_id.barcode"):
            found = self.env["mrp.production"].search(
                [*self._open_domain(), (field, "=", code)], limit=2
            )
            if len(found) == 1:
                return self._key(found)
        return False

    @api.model
    def _key(self, work):
        return f"mo-{work.id}" if self._is_order(work) else work.id

    @api.model
    def _order_state(self, production, active):
        if production.state in ("done", "cancel"):
            return production.state
        if active and all(w.state == "done" for w in active):
            return "close"
        return "ready" if production.state == "confirmed" else "progress"

    @api.model
    def _order_card(self, production):
        active = self._active(production)
        now = active.filtered(lambda w: w.state == "progress") or active.filtered(
            lambda w: w.state in ("ready", "blocked")
        )
        late = production.date_deadline
        moves = production.move_raw_ids
        return {
            "id": self._key(production),
            "name": ", ".join(
                (now if now[:1].state == "progress" else now[:1]).mapped("name")
            ),
            "order": production.name,
            "product": production.product_id.display_name,
            "state": self._order_state(production, active),
            "qty": production.product_qty,
            "made": active[-1:].qty_produced,
            "unit": production.product_uom_id.name,
            "start": fields.Datetime.to_string(production.date_start),
            "late": bool(late and late < fields.Datetime.now()),
            "priority": production.priority == "1",
            "running": [
                one for workorder in active for one in self._running(workorder)
            ],
            "assigned": sorted(
                set(active.sudo().pan_assigned_employee_ids.mapped("name"))
            ),
            "todo": 0 if active else self._steps_todo(production),
            "available": self._availability(moves),
        }

    # -- its screen ----------------------------------------------------------------------------

    @api.model
    def _order_payload(self, production, operator):
        self = self.with_company(production.company_id)
        production = production.with_company(production.company_id)
        active = self._active(production)
        return {
            **self._order_card(production),
            **self._who(operator),
            **self._production_payload(production),
            "by_order": True,
            "workorders": [
                {**self._card(w), "workcenter": w.workcenter_id.name} for w in active
            ],
            "workcenter": {
                "id": 0,
                "name": production.name,
                "blocked": False,
                "blocked_by": "",
                "allowed": True,
            },
            "not_allowed": "",
            "place": "",
            "is_last": not active,
            "waits_for": "",
            "minutes": 0,
            "expected": 0,
            "failed": 0,
            "mine": False,
            "undo": 0,
            "undo_done": False,
            "elsewhere": [],
            "steps": [] if active else self._steps(production),
            **self._goods(production),
        }

    # -- the amount, at closing ----------------------------------------------------------------

    @api.model
    def _set_amount_made(self, production, op):
        """The amount of an order without work orders. Odoo fills in the components of it that nobody corrected."""
        uom = production.product_uom_id
        qty = uom.round(self._number(op, "qty"))
        if uom.is_zero(qty):
            raise Refused("number", self.env._("Enter an amount."))
        if uom.compare(qty, production.product_qty) > 0 and "more" not in self._yes(op):
            raise Ask(
                self.env._(
                    "%(made)s instead of %(asked)s?",
                    made=f"{qty:g}",
                    asked=f"{production.product_qty:g} {uom.name}",
                ),
                [{"key": "more", "label": self.env._("Yes")}],
            )
        self._check_lots_of(production, qty)
        production.qty_producing = qty
        production._set_qty_producing(False)

    # -- whether the components are there ------------------------------------------------------

    @api.model
    def _availability(self, moves):
        """As Odoo forecasts it: available, expected at a date, or missing. Nothing when nothing has to come."""
        moves = moves.filtered(
            lambda m: m.state not in ("done", "cancel") and not self._is_by_hand(m)
        )
        if not moves:
            return False
        if any(self._is_missing(move) for move in moves):
            return {"state": "missing"}
        dates = [d for d in moves.mapped("forecast_expected_date") if d]
        if not dates:
            return {"state": "available"}
        return {"state": "expected", "date": fields.Datetime.to_string(max(dates))}

    @api.model
    def _is_available(self, moves):
        found = self._availability(moves)
        return not found or found["state"] == "available"

    @api.model
    def _is_missing(self, move):
        need = 0 if move.state == "draft" else move.product_qty
        return move.product_id.uom_id.compare(move.forecast_availability, need) < 0
