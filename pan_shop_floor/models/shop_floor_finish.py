# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import Command, api, models

from .shop_floor import Ask, Refused


class PanShopFloor(models.AbstractModel):
    """The amount, Done and closing the order."""

    _inherit = "pan.shop.floor"

    @api.model
    def _yes(self, op):
        """What the operator said yes to."""
        yes = op.get("yes")
        return {str(key) for key in yes} if isinstance(yes, list) else set()

    @api.model
    def _set_made(self, workorder, op):
        qty = self._number(op, "qty")
        failed = self._number(op, "failed") if op.get("failed") else 0
        uom = workorder.product_uom_id
        self._check_seen(
            uom, op.get("seen"), workorder.qty_produced, self.env._("The amount")
        )
        asked = self._asked(workorder)
        yes = self._yes(op)
        if uom.compare(qty + failed, asked) > 0 and "more" not in yes:
            raise Ask(
                self.env._(
                    "%(made)s instead of %(asked)s?",
                    made=f"{qty + failed:g}",
                    asked=f"{asked:g} {uom.name}",
                ),
                [{"key": "more", "label": self.env._("Yes")}],
            )
        workorder.qty_produced = uom.round(qty)

    @api.model
    def _op_amount(self, workorder, op, employee, age):
        self._check_open(workorder)
        self._set_made(workorder, op)

    @api.model
    def _op_done(self, workorder, op, employee, age):
        self._check_open(workorder)
        if self._steps_todo(workorder):
            raise Refused("steps", self.env._("There are steps to do."))
        # Before the amount: Odoo counts the serial numbers when that changes.
        failed_lots = self._take_failed_lots(workorder, op)
        self._set_made(workorder, op)
        if workorder.product_uom_id.is_zero(workorder.qty_produced):
            raise Refused("number", self.env._("Enter an amount."))
        if op.get("failed"):
            workorder.pan_qty_failed = workorder.product_uom_id.round(op["failed"])
            self._after_failed(workorder, op, failed_lots)
        self._check_lots(workorder)
        self._check_scanned(self._components(workorder), op)
        for move in self._components(workorder):
            if (
                move.has_tracking == "none"
                and move.state != "done"
                and not self._is_by_hand(move)
            ):
                # What was not corrected goes with what is made here, not with what was planned.
                made = workorder._pan_qty_out() + workorder.pan_qty_failed
                move._set_quantity_done(move.product_uom.round(made * move.unit_factor))
                move.picked = True
        self._set_byproducts(workorder)
        times = self._open_times(workorder)
        before = workorder.time_ids - times
        workorder.button_finish()
        if workorder.state != "done":
            raise Refused("error", self.env._("The work order is not done."))
        self._cut_times(workorder.time_ids - before, employee, age)

    @api.model
    def _set_byproducts(self, workorder):
        """What this operation gives beside the product goes with what was made too. Odoo would take what was started.
        Of an operation with nothing left to do here: with what came in, also when that fails now."""
        moves = workorder.production_id.move_byproduct_ids.filtered(
            lambda m: (
                m.workorder_id
                and self._place(m) == workorder
                and not m.picked
                and m.state not in ("done", "cancel")
            )
        )
        for move in moves:
            made = workorder._pan_qty_out()
            if move.workorder_id != workorder:
                made += workorder.pan_qty_failed
            move._set_quantity_done(move.product_uom.round(made * move.unit_factor))
        moves.picked = True

    @api.model
    def _take_failed_lots(self, workorder, op):
        """The serial numbers of what was made and is not good: they do not go on either."""
        production = workorder.production_id
        names = op.get("failed_lots")
        if production.product_tracking != "serial" or not isinstance(names, list):
            return self.env["stock.lot"]
        names = {str(name) for name in names}
        lots = production.lot_producing_ids.filtered(lambda lot: lot.name in names)
        if lots and len(lots) != self._number(op, "failed"):
            raise Refused("lot", self.env._("Choose the serial numbers that failed."))
        production.lot_producing_ids = [Command.unlink(lot.id) for lot in lots]
        return lots

    @api.model
    def _failed_text(self, workorder, lots):
        text = self.env._(
            "%(failed)s failed at %(workorder)s",
            failed=f"{workorder.pan_qty_failed:g} {workorder.product_uom_id.name}",
            workorder=workorder.name,
        )
        return f"{text}: {', '.join(lots.mapped('name'))}" if lots else text

    @api.model
    def _after_failed(self, workorder, op, lots):
        """Scrapped: it never came into stock, so there is nothing to take out of it."""
        workorder.production_id.message_post(
            body=self.env._("%s. Scrapped.", self._failed_text(workorder, lots))
        )

    @api.model
    def _check_lots(self, workorder):
        """What is made has its lot, or a serial number each, before the last work order is done."""
        production = workorder.production_id
        others = production.workorder_ids - workorder
        if production.product_tracking == "none" or any(
            other.state not in ("done", "cancel") for other in others
        ):
            return
        # Whichever is done last: what is made is what came out of the last one.
        last = self._active(production)[-1:]
        self._check_lots_of(production, last.qty_produced)

    @api.model
    def _check_lots_of(self, production, qty):
        if production.product_tracking == "none":
            return
        lots = production.lot_producing_ids
        if not lots:
            raise Refused("lot", self.env._("Enter the lot or serial number."))
        if production.product_tracking == "serial":
            made = production.product_uom_id._compute_quantity(
                qty, production.product_id.uom_id
            )
            if len(lots) != round(made):
                raise Refused(
                    "lot",
                    self.env._(
                        "%(lots)s serial numbers for %(made)s made.",
                        lots=len(lots),
                        made=f"{made:g}",
                    ),
                )

    @api.model
    def _op_close(self, workorder, op, employee, age):
        """Close the manufacturing order: Odoo's own Produce, with its questions as questions here."""
        production = self._order_of(workorder)
        if production.state == "done":
            raise Refused(
                "closed", self.env._("%s is closed already.", production.name)
            )
        if production.state == "cancel":
            raise Refused("closed", self.env._("%s was cancelled.", production.name))
        todo = production.workorder_ids.filtered(
            lambda w: w.state not in ("done", "cancel")
        )
        if todo:
            raise Refused(
                "steps",
                self.env._(
                    "Work orders to do: %s", ", ".join(todo.mapped("display_name"))
                ),
            )
        if self._steps_todo(workorder):
            raise Refused("steps", self.env._("There are steps to do."))
        # Somebody can do a step again after Done.
        steps = production.workorder_ids.filtered(self._steps_todo)
        if steps:
            raise Refused(
                "steps",
                self.env._("Steps to do: %s", ", ".join(steps.mapped("display_name"))),
            )
        last = self._active(production)[-1:]
        if not last:
            self._set_amount_made(production, op)
        elif production.product_tracking == "serial":
            # They can be changed after Done, too.
            self._check_lots(last)
        self._check_scanned(
            production.move_raw_ids, op, self._done_here(production.workorder_ids)
        )
        if last.qty_produced:
            # What came out of the last one is there, also when an earlier one counted less, or nothing because it had
            # nothing to do: Odoo takes the least.
            self._set_total(production, last.qty_produced)
        yes = self._yes(op)
        scanned = []
        if self._halfway_moves(production):
            # First of all: what is halfway goes on in the backorder, or it was used for nothing.
            if not yes & {"backorder", "no_backorder"}:
                self._ask_backorder(production, last.qty_produced)
            if "backorder" in yes:
                scanned = self._take_along(production)
        if "no_backorder" in yes:
            self._use_up(production)
        if production.consumption != "strict" and self._only_failed(production):
            yes.add("consumption")
        # Odoo books the expected time of a work order that has none: that is not the time of who closes it.
        context = {"skip_redirection": True, "pan_employee_id": False}
        if "consumption" in yes:
            self._check_may_differ(production)
            context["skip_consumption"] = True
        if yes & {"backorder", "no_backorder"}:
            context["skip_backorder"] = True
            # The yes can be to an older question: there is only a backorder of something.
            left = production.product_uom_id.compare(
                production.product_qty, production.qty_producing
            )
            context["mo_ids_to_backorder"] = (
                production.ids if "backorder" in yes and left > 0 else []
            )
        others = production.production_group_id.production_ids
        answer = production.with_context(**context).button_mark_done()
        if production.state != "done":
            self._ask_for(production, answer)
            raise Refused("error", self.env._("%s is not closed.", production.name))
        self._put_along(production.production_group_id.production_ids - others, scanned)

    @api.model
    def _set_total(self, production, qty):
        """How many were made. A by-product of no operation in particular goes with it, unless somebody put it right: Odoo
        has filled in what the order asks, or what it took for made."""
        before = production.qty_producing
        if production.product_uom_id.compare(before, qty) == 0:
            return
        moves = production.move_byproduct_ids.filtered(
            lambda m: (
                not m.operation_id
                and not m.picked
                and m.state not in ("done", "cancel")
                and any(
                    m.product_uom.compare(m.quantity, m.product_uom.round(filled)) == 0
                    for filled in (before * m.unit_factor, m.product_uom_qty)
                )
            )
        )
        production.qty_producing = qty
        for move in moves:
            move._set_quantity_done(move.product_uom.round(qty * move.unit_factor))

    @api.model
    def _done_here(self, workorders):
        """Those that were finished on the shop floor, and not in the office."""
        return self._done_taps(workorders).workorder_id.with_env(self.env)

    @api.model
    def _only_failed(self, production):
        """Whether more was used only because some failed, which was said at Done."""
        issues = production._get_consumption_issues()
        if not issues or not any(production.workorder_ids.mapped("pan_qty_failed")):
            return False
        for _order, product, used, _expected in issues:
            moves = production.move_raw_ids.filtered(
                lambda m: m.product_id == product and m.state != "cancel"
            )
            if any(moves.mapped("additional")):
                return False
            right = sum(
                move.product_uom._compute_quantity(
                    (production.qty_producing + self._failed_with(move))
                    * move.unit_factor,
                    product.uom_id,
                    round=False,
                )
                for move in moves
            )
            if product.uom_id.compare(used, right):
                return False
        return True

    @api.model
    def _check_may_differ(self, production):
        if production.consumption == "strict" and not self.env.user.has_group(
            "mrp.group_mrp_manager"
        ):
            raise Refused(
                "strict",
                self.env._("The components differ from the bill of materials."),
            )

    @api.model
    def _ask_for(self, production, answer):
        """The question behind a dialog Odoo would open."""
        dialog = answer.get("res_model") if isinstance(answer, dict) else None
        if dialog == "mrp.consumption.warning":
            self._check_may_differ(production)
            issues = production._get_consumption_issues()
            raise Ask(
                "\n".join(
                    self.env._(
                        "%(product)s: %(used)s instead of %(expected)s",
                        product=product.display_name,
                        used=f"{used:g}",
                        expected=f"{expected:g} {product.uom_id.name}",
                    )
                    for _order, product, used, expected in issues
                ),
                [{"key": "consumption", "label": self.env._("Confirm")}],
            )
        if dialog == "mrp.production.backorder":
            self._ask_backorder(production, production.qty_producing)
        if production.product_tracking != "none" and not production.lot_producing_ids:
            raise Refused("lot", self.env._("Enter the lot or serial number."))
