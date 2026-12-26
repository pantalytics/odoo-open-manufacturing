# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, models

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
        uom = workorder.product_uom_id
        self._check_seen(
            uom, op.get("seen"), workorder.qty_produced, self.env._("The amount")
        )
        asked = self._asked(workorder)
        yes = self._yes(op)
        if uom.compare(qty, asked) > 0 and "more" not in yes:
            raise Ask(
                self.env._(
                    "%(made)s instead of %(asked)s?",
                    made=f"{qty:g}",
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
        for move in self._components(workorder):
            if (
                move.has_tracking != "none"
                and move.product_uom.compare(self._needed(move), 0) > 0
                and not move.move_line_ids.filtered(lambda x: x.picked and x.lot_id)
                and not (move.manual_consumption and move.picked)
            ):
                raise Refused(
                    "component",
                    self.env._("Choose the lot of %s.", move.product_id.display_name),
                )
        self._set_made(workorder, op)
        if workorder.product_uom_id.is_zero(workorder.qty_produced):
            raise Refused("number", self.env._("Enter an amount."))
        self._check_lots(workorder)
        for move in self._components(workorder):
            if move.has_tracking == "none" and move.state != "done" and not move.picked:
                # What was not corrected goes with what is made here, not with what was planned.
                move._set_quantity_done(
                    move.product_uom.round(workorder.qty_produced * move.unit_factor)
                )
                move.picked = True
        times = self._open_times(workorder)
        before = workorder.time_ids - times
        workorder.button_finish()
        if workorder.state != "done":
            raise Refused("error", self.env._("The work order is not done."))
        self._cut_times(workorder.time_ids - before, age)

    @api.model
    def _check_lots(self, workorder):
        """What is made has its lot, or a serial number each, before the last work order is done."""
        production = workorder.production_id
        others = production.workorder_ids - workorder
        if production.product_tracking == "none" or any(
            other.state not in ("done", "cancel") for other in others
        ):
            return
        lots = production.lot_producing_ids
        if not lots:
            raise Refused("lot", self.env._("Enter the lot or serial number."))
        if production.product_tracking == "serial":
            made = workorder.product_uom_id._compute_quantity(
                workorder.qty_produced, production.product_id.uom_id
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
        production = workorder.production_id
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
        yes = self._yes(op)
        context = {"skip_redirection": True}
        if "consumption" in yes:
            self._check_may_differ(production)
            context["skip_consumption"] = True
        if yes & {"backorder", "no_backorder"}:
            context["skip_backorder"] = True
            context["mo_ids_to_backorder"] = (
                production.ids if "backorder" in yes else []
            )
        answer = production.with_context(**context).button_mark_done()
        if production.state != "done":
            self._ask_for(production, answer)
            raise Refused("error", self.env._("%s is not closed.", production.name))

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
            raise Ask(
                self.env._(
                    "%(made)s of %(asked)s made.",
                    made=f"{production.qty_producing:g}",
                    asked=f"{production.product_qty:g} {production.product_uom_id.name}",
                ),
                [
                    {"key": "backorder", "label": self.env._("Create Backorder")},
                    {"key": "no_backorder", "label": self.env._("No Backorder")},
                ],
            )
        if production.product_tracking != "none" and not production.lot_producing_ids:
            raise Refused("lot", self.env._("Enter the lot or serial number."))
