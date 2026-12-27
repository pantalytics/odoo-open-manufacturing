# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.fields import Command
from odoo.tests import tagged

from .common import PlmCommon


@tagged("post_install", "-at_install")
class TestOrderBought(PlmCommon):
    """Use New Version on an order with components that have lots, or that are bought for it."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.oak = cls.env["product.product"].create(
            {"name": "Oak", "is_storable": True, "tracking": "lot"}
        )

    def _add(self, product, quantity=2):
        self.bom.bom_line_ids = [
            Command.create({"product_id": product.id, "product_qty": quantity})
        ]

    def _order(self):
        order = self.env["mrp.production"].create(
            {"product_id": self.table.id, "product_qty": 6, "bom_id": self.bom.id}
        )
        order.action_confirm()
        return order

    def _next(self, edit):
        change = self._change(stage_id=self.new.id)
        edit(change.new_bom_id)
        change.stage_id = self.ready
        change.action_apply()
        self.bom = change.new_bom_id
        self.env.invalidate_all()
        return self.bom

    def _move(self, order, product):
        return order.move_raw_ids.filtered(lambda m: m.product_id == product)

    def test_lots_on_the_tablet(self):
        """Every tap there says that lots are consumed by hand. For what has none it was somebody's choice."""
        self._add(self.oak)
        order, other = self._order(), self._order()
        self._move(order, self.oak).manual_consumption = True
        screw = self._move(other, self.screw)
        screw.manual_consumption = not screw.manual_consumption
        new = self._next(
            lambda bom: self._line(bom, self.oak).write({"product_qty": 3})
        )
        self.assertFalse(order.pan_keeps_version)
        order.action_pan_new_version()
        self.assertEqual(order.bom_id, new)
        self.assertEqual(self._move(order, self.oak).product_uom_qty, 18)
        self.assertEqual(other.pan_keeps_version, "Components changed")

    def test_request_for_quotation(self):
        """Only with purchase_stock: the run `all` of tools/ci_test.sh has it."""
        if "created_purchase_line_ids" not in self.env["stock.move"]._fields:
            return
        mto = self.env.ref("stock.route_warehouse0_mto")
        mto.active = True
        routes = mto | self.env.ref("purchase_stock.route_warehouse0_buy")
        planner = self.operator
        planner.group_ids += self.env.ref("stock.group_stock_user")
        edits = {
            "less": lambda bom, leg: self._line(bom, leg).write({"product_qty": 1}),
            "more": lambda bom, leg: self._line(bom, leg).write({"product_qty": 3}),
            "none": lambda bom, leg: self._line(bom, leg).unlink(),
            "same": lambda bom, leg: bom.write({"produce_delay": 3}),
        }
        first = self.bom
        for state in ("draft", "sent", "to approve", "purchase"):
            for what, edit in edits.items():
                with self.subTest(state=state, what=what):
                    self.bom = first.copy()
                    vendor = self.env["res.partner"].create({"name": "Legs"})
                    leg = self.env["product.product"].create(
                        {
                            "name": "Leg",
                            "is_storable": True,
                            "route_ids": [Command.set(routes.ids)],
                            "seller_ids": [Command.create({"partner_id": vendor.id})],
                        }
                    )
                    self._add(leg)
                    order = self._order()
                    line = self._move(order, leg).created_purchase_line_ids
                    self.assertEqual(line.product_qty, 12)
                    if state == "purchase":
                        line.order_id.button_confirm()
                    else:
                        line.order_id.state = state
                    old = self.bom
                    new = self._next(lambda bom, edit=edit, leg=leg: edit(bom, leg))
                    order = order.with_user(planner)
                    if state == "draft" or what == "same":
                        self.assertFalse(order.pan_keeps_version)
                        order.action_pan_new_version()
                        self.assertEqual(order.bom_id, new)
                        needs = {"less": 6, "more": 18, "none": 0, "same": 12}[what]
                        self.assertEqual(
                            sum(line.exists().mapped("product_qty")), needs
                        )
                    else:
                        self.assertEqual(order.pan_keeps_version, "Components ordered")
                        self.assertEqual(order.bom_id, old)
                        self.assertEqual(line.product_qty, 12)
