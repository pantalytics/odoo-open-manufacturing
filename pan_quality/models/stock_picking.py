# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models


class StockPicking(models.Model):
    _name = "stock.picking"
    _inherit = ["stock.picking", "pan.quality.document"]

    pan_check_ids = fields.One2many("pan.quality.check", "picking_id", "Checks")
    pan_alert_ids = fields.One2many("pan.quality.alert", "picking_id", "Quality Alerts")
    pan_alert_count = fields.Integer("Alerts", compute="_compute_pan_alert_count")

    @api.depends("pan_alert_ids")
    def _compute_pan_alert_count(self):
        for picking in self:
            picking.pan_alert_count = len(picking.pan_alert_ids)

    def _pan_check_link(self):
        return {"picking_id": self.id}

    def _pan_alert_values(self):
        products = self.move_ids.product_id
        return {
            **super()._pan_alert_values(),
            "partner_id": self.partner_id.id,
            "product_id": products.id if len(products) == 1 else False,
        }

    def _pan_plan(self, on_demand=False):
        plan = super()._pan_plan(on_demand)
        points = self.env["pan.quality.point"]._for_operation(
            self.picking_type_id, self.company_id, on_demand
        )
        no_product = self.env["product.product"]
        moves = self.move_ids.filtered(
            lambda m: (
                m.state != "cancel"
                and not m.scrap_id
                and (m.product_uom_qty > 0 or m.quantity > 0)
            )
        )
        for point in points:
            mine = moves.filtered(lambda m, point=point: point._is_for(m.product_id))
            if not mine:
                continue
            if point.measure_on == "operation":
                plan.append((point, no_product, None, False, {}))
            elif point.measure_on == "product":
                plan += [
                    (point, product, None, False, {}) for product in mine.product_id
                ]
            else:
                lines = mine.move_line_ids.filtered(lambda line: line.quantity > 0)
                plan += [
                    (point, line.product_id, line, line._pan_lot_name(), {})
                    for line in lines
                ]
        return plan

    def _pan_checks_of(self, moves):
        """The checks these moves have to wait for: of the transfer as a whole, and of what moves now."""
        self.ensure_one()
        lines = moves.move_line_ids
        # Odoo moves only what is picked, when something of it is.
        return self._pan_checks_on(lines.filtered("picked") or lines)

    def _pan_checks_on(self, lines, moved=None):
        """The checks of the transfer as a whole and of these lines. `moved`: all lines that go on, when it is more."""
        lots = {(line.product_id, line._pan_lot_name()) for line in lines}

        def is_of(check):
            if not check.product_id:
                return True
            if check.lot_name:
                return (check.product_id, check.lot_name) in lots
            if check._is_of_one_line():
                return check.move_line_id in lines | lines.pan_split_from_id
            return check.product_id in lines.product_id

        checks = self.sudo().pan_check_ids.filtered(is_of)
        return checks.filtered(lambda c: not self._pan_only_good(c, moved or lines))

    def _pan_only_good(self, check, lines):
        """Of the goods that failed no more goes on than was said to be good."""
        if check.state != "fail" or check.good_qty <= 0:
            return False
        now = sum((lines & check._lines()).mapped("quantity_product_uom"))
        return check.product_id.uom_id.compare(now, check.good_qty) <= 0

    def _pan_products(self, point):
        return self.move_ids.product_id.filtered(point._is_for)

    def _pan_counted(self, product):
        [(before,)] = (
            self.env["stock.move"]
            .sudo()
            ._read_group(
                [
                    ("picking_id", "<", self.id),
                    ("picking_id.picking_type_id", "=", self.picking_type_id.id),
                    ("product_id", "=", product.id),
                    ("state", "!=", "cancel"),
                    ("scrap_id", "=", False),
                ],
                [],
                ["product_qty:sum"],
            )
        )
        own = self.move_ids.filtered(
            lambda m: m.product_id == product and m.state != "cancel" and not m.scrap_id
        )
        return before or 0, sum(own.mapped("product_qty"))

    def _pan_moves_now(self):
        """What Validate would move: what is picked, or everything with a quantity when nothing is."""
        moves = self.move_ids.filtered(lambda m: m.state not in ("done", "cancel"))
        picked = moves.filtered("picked")
        if self.state == "draft":
            return picked or moves
        return (picked or moves).filtered(lambda m: m.quantity > 0)

    def _pan_guard(self, moves):
        """Right before these moves are done."""
        self._pan_touch()
        self._pan_sync_checks(closed=True)
        checks = self._pan_checks_of(moves)
        others = self._pan_other_checks(moves)
        self._pan_send_failed(checks | others, moves)
        self._pan_refuse(checks)
        self._pan_refuse(others)

    def button_validate(self):
        todo = self.filtered(lambda p: p.state not in ("done", "cancel"))
        todo._pan_sync_checks()
        checks = self.env["pan.quality.check"].sudo()
        for picking in todo:
            moves = picking._pan_moves_now()
            if moves:
                checks |= picking._pan_checks_of(moves)
                checks |= picking._pan_other_checks(moves)
        return todo._pan_ask_checks(checks) or super().button_validate()

    def _pan_other_checks(self, moves):
        """The checks of other documents that end together with these moves."""
        return self.env["pan.quality.check"].sudo()

    def _action_done(self):
        res = super()._action_done()
        # What did not move is on the backorder now, with a check of its own.
        self._pan_drop_open_checks(lambda picking: picking.state == "done")
        return res

    def action_cancel(self):
        res = super().action_cancel()
        self._pan_drop_open_checks(lambda picking: picking.state == "cancel")
        return res

    def _pan_drop_open_checks(self, when):
        checks = self.filtered(when).sudo().pan_check_ids
        checks.filtered(lambda c: c.state == "none").unlink()

    def _create_backorder(self, backorder_moves=None):
        # The checks that go along were taken when the moves were: `_pan_take_checks`.
        backorders = super()._create_backorder(backorder_moves=backorder_moves)
        backorders._pan_sync_checks()
        return backorders
