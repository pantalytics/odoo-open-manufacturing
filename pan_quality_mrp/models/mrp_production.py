# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models
from odoo.exceptions import UserError


class MrpProduction(models.Model):
    _name = "mrp.production"
    _inherit = ["mrp.production", "pan.quality.document"]

    pan_check_ids = fields.One2many("pan.quality.check", "production_id", "Checks")
    pan_alert_ids = fields.One2many(
        "pan.quality.alert", "production_id", "Quality Alerts"
    )
    pan_alert_count = fields.Integer("Alerts", compute="_compute_pan_alert_count")

    @api.depends("pan_alert_ids")
    def _compute_pan_alert_count(self):
        for production in self:
            production.pan_alert_count = len(production.pan_alert_ids)

    @api.depends(
        "workorder_ids.state",
        "move_finished_ids",
        "move_finished_ids.quantity",
        "move_finished_ids.product_uom",
    )
    def _get_produced_qty(self):
        """Odoo adds up the finished moves as if all are in the unit of the order. After a part failed they are in
        the unit of the product."""
        res = super()._get_produced_qty()
        for production in self:
            unit = production.product_uom_id
            moves = production.move_finished_ids.filtered(
                lambda m, p=production: (
                    m.state != "cancel" and m.picked and m.product_id == p.product_id
                )
            )
            if moves.product_uom - unit:
                made = sum(
                    m.product_uom._compute_quantity(m.quantity, unit, round=False)
                    for m in moves
                )
                production.qty_produced = unit.round(made)
        return res

    def _pan_check_link(self):
        return {"production_id": self.id}

    def _pan_alert_values(self):
        return {**super()._pan_alert_values(), "product_id": self.product_id.id}

    def _pan_plan(self, on_demand=False):
        plan = super()._pan_plan(on_demand)
        points = self.env["pan.quality.point"]._for_operation(
            self.picking_type_id, self.company_id, on_demand
        )
        for point in points:
            plan += self._pan_plan_point(point, {"workorder_id": False})
        for workorder in self.workorder_ids:
            before = workorder.qty_reported_from_previous_wo
            if not on_demand and before >= workorder.qty_production > 0:
                continue  # all of it was made, and checked, in the order this one is a backorder of
            for point in workorder.operation_id.sudo().pan_point_ids:
                if (point.frequency == "on_demand") == on_demand:
                    plan += self._pan_plan_point(point, {"workorder_id": workorder.id})
        return plan

    def _pan_products(self, point):
        return self.product_id.filtered(point._is_for)

    def _pan_counted(self, product):
        [(before,)] = (
            self.env["mrp.production"]
            .sudo()
            ._read_group(
                [
                    ("id", "<", self.id),
                    ("picking_type_id", "=", self.picking_type_id.id),
                    ("product_id", "=", product.id),
                    ("state", "!=", "cancel"),
                ],
                [],
                ["product_uom_qty:sum"],
            )
        )
        own = self.product_uom_qty if self.product_id == product else 0
        return before or 0, own

    def _pan_keeps(self, check):
        """Deleting a work order does not get rid of its checks. A new one for the same operation does."""
        operation = check.point_id.operation_id
        return (
            operation
            and not check.workorder_id
            and operation not in self.workorder_ids.operation_id
        ) or super()._pan_keeps(check)

    def _pan_plan_point(self, point, extra):
        moves = self.move_finished_ids.filtered(lambda m: m.state != "cancel")
        products = (self.product_id | moves.product_id).filtered(point._is_for)
        if extra["workorder_id"]:
            products &= self.product_id
        if not products:
            return []
        if point.measure_on == "operation":
            return [(point, self.env["product.product"], None, False, extra)]
        if point.measure_on == "product" or self.product_id not in products:
            return [(point, product, None, False, extra) for product in products]
        no_line = self.env["stock.move.line"]
        if self.product_tracking == "none":
            return [(point, self.product_id, no_line, False, extra)]
        # Without a lot there is nothing yet to look at.
        return [
            (point, self.product_id, no_line, name, extra)
            for name in self.lot_producing_ids.mapped("name")
        ]

    def action_confirm(self):
        res = super().action_confirm()
        self._pan_sync_checks()
        return res

    def _action_confirm_mo_backorders(self):
        res = super()._action_confirm_mo_backorders()
        self._pan_sync_checks()
        return res

    def _action_cancel(self):
        res = super()._action_cancel()
        merging = self.env.context.get("pan_merging") or []
        cancelled = self.filtered(
            lambda p: p.state == "cancel" and p.id not in merging
        ).sudo()
        cancelled.pan_check_ids.filtered(lambda c: c.state == "none").unlink()
        return res

    def button_mark_done(self):
        todo = self.filtered(lambda p: p.state not in ("done", "cancel"))
        for production in todo:
            production._pan_make_lot()
        todo._pan_sync_checks()
        checks = todo.sudo().pan_check_ids
        return todo._pan_ask_checks(checks) or super().button_mark_done()

    def _pan_make_lot(self):
        """Odoo makes the lot while it closes the order. A check per lot has to be done before that."""
        if self.lot_producing_ids or self.product_tracking == "none":
            return
        points = self.env["pan.quality.point"]._for_operation(
            self.picking_type_id, self.company_id
        )
        points |= self.workorder_ids.operation_id.sudo().pan_point_ids
        per_lot = points.filtered(
            lambda p: p.measure_on == "line" and p._is_for(self.product_id)
        )
        if per_lot and (self.product_tracking == "lot" or self.product_qty == 1):
            self.action_generate_serial()

    def _pan_guard(self, moves=None):
        """Right before the order is done."""
        self._pan_touch()
        self._pan_sync_checks(closed=True)
        checks = self.sudo().pan_check_ids
        if moves and self.bom_id.type != "subcontract":
            self._pan_send_failed(checks, moves)
        self._pan_refuse(checks)

    def _split_productions(self, *args, **kwargs):
        """An order that is split before it was made: what is asked of it is asked of each part."""
        checks = self.sudo().pan_check_ids
        # Odoo copies the lines, and what goes elsewhere is worked out per part.
        checks._sent_lines()._pan_take_back()
        orders = super()._split_productions(*args, **kwargs)
        old = self.browse()
        for order in orders:
            if order in self:
                old = order
            else:
                order._pan_take_checks(old)
        checks._send_to_failure_location()
        return orders

    def action_merge(self):
        """What nobody looked at yet, or what failed, is in the new order."""
        merging = self.with_context(pan_merging=self.ids)
        action = super(MrpProduction, merging).action_merge()
        order = self.browse(action["res_id"])
        for old in self:
            order._pan_take_checks(old)
        checks = self.sudo().pan_check_ids
        checks.filtered(lambda c: c.state == "none").unlink()
        return action

    def _pan_goes_along(self, check):
        """When it closes with a backorder, what failed goes to its failure location now and the backorder makes others.
        Unless more failed than is made now, or all of it: the rest is what the backorder is about."""
        closing = self.id in (self.env.context.get("mo_ids_to_backorder") or [])
        if closing and check.failure_location_id and check.failed_qty:
            failed = check.failed_lots or {None: check.failed_qty}
            there = check._failed_from()
            there[None] = sum(there.values())
            unit = check._failed_product().uom_id
            if all(unit.compare(q, there.get(n, 0)) <= 0 for n, q in failed.items()):
                return False
        return super()._pan_goes_along(check)

    def _pan_still_has(self, check):
        return self.state != "cancel"

    def _pan_has_goods(self, check, old):
        """Without a lot yet, nobody knows which ones these are."""
        names = self._pan_lot_names(check.product_id)
        return not check.lot_name or not names or check.lot_name in names

    def _pan_has_operation(self, point):
        return bool(point.operation_id & self.workorder_ids.operation_id)

    def _pan_along_values(self, check):
        old = check.workorder_id
        same = self.workorder_ids.filtered(
            lambda w: w.operation_id == old.operation_id and w.name == old.name
        )
        names = self._pan_lot_names(check.product_id)
        return {
            **super()._pan_along_values(check),
            "lot_name": check.lot_name if check.lot_name in names else False,
            "workorder_id": same[:1].id if old else False,
        }

    def _pan_correct_quantity(self, quantity):
        """{move: quantity} for a done order of which `quantity` was made in all. Odoo gives every finished move the
        whole of it, also the one of what failed, and in the unit of the order."""
        self.ensure_one()
        product, unit = self.product_id, self.product_id.uom_id
        moves = self.move_finished_ids.filtered(
            lambda m: m.product_id == product and m.state == "done"
        )
        failed = moves.filtered(lambda m: m.move_line_ids.pan_failed_check_id)
        if len(moves) < 2 or not failed:
            return {}
        made = self.product_uom_id._compute_quantity(quantity, unit, round=False)
        gone = sum(
            m.product_uom._compute_quantity(m.quantity, unit, round=False)
            for m in failed
        )
        good, left = moves - failed, unit.round(made - gone)
        if unit.compare(left, 0) < 0 or (left and not good):
            raise UserError(
                self.env._(
                    "%(document)s: %(failed)s failed, so the quantity cannot be %(quantity)s.",
                    document=self.display_name,
                    failed=f"{gone:g} {unit.name}",
                    quantity=f"{quantity:g} {self.product_uom_id.name}",
                )
            )
        amounts = {move.id: move.quantity for move in failed}
        for move in good:
            amounts[move.id] = unit._compute_quantity(left, move.product_uom)
            left = 0
        return amounts

    def write(self, vals):
        if "qty_producing" in vals:
            amounts = {}
            for order in self.filtered(lambda p: p.state == "done"):
                amounts.update(order._pan_correct_quantity(vals["qty_producing"]))
            if amounts:
                self = self.with_context(pan_amounts=amounts)
        if vals.get("state") == "done":
            for production in self.filtered(lambda p: p.state != "done"):
                # Cancelling an order that consumed something also ends as done.
                if set(production.move_finished_ids.mapped("state")) - {"cancel"}:
                    production._pan_guard()
        return super().write(vals)
