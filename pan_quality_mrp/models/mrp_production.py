# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models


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
        cancelled = self.filtered(lambda p: p.state == "cancel").sudo()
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

    def write(self, vals):
        if vals.get("state") == "done":
            for production in self.filtered(lambda p: p.state != "done"):
                # Cancelling an order that consumed something also ends as done.
                if set(production.move_finished_ids.mapped("state")) - {"cancel"}:
                    production._pan_guard()
        return super().write(vals)
