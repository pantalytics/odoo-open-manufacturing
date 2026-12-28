# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import ShopFloorCommon


@tagged("post_install", "-at_install")
class TestChangeQuantity(ShopFloorCommon):
    """The office changes the quantity of an order that is worked on."""

    def _change(self, order, quantity):
        return self.env["change.production.qty"].create(
            {"mo_id": order.id, "product_qty": quantity}
        )

    def test_more_after_done(self):
        order = self._order()
        saw = order.workorder_ids[0]
        self.ok(saw, "done", qty=5, seen=0)
        self._change(order, 8).change_prod_qty()
        self.assertEqual(saw.state, "progress")
        self.ok(saw, "done", qty=8, seen=5)
        self.finish(order, 8)
        self.assertEqual(self.on_hand(self.wood), 1000 - 16)
        self.assertEqual(self.on_hand(self.table), 8)

    def test_what_was_put_right_stays(self):
        order = self._order()
        saw = order.workorder_ids[0]
        move = order.move_raw_ids
        self.ok(saw, "component", move=move.id, qty=13, seen=10)
        self.ok(saw, "done", qty=5, seen=0)
        self._change(order, 8).change_prod_qty()
        self.ok(saw, "done", qty=8, seen=5)
        self.finish(order, 8, "consumption")
        self.assertEqual(self.on_hand(self.wood), 1000 - 13)

    def test_closed_in_the_meantime(self):
        order = self._order(quantity=3)
        order.workorder_ids.unlink()
        change = self._change(order, 6)
        self.ok(order, "close", qty=3)
        with self.assertRaises(UserError):
            change.change_prod_qty()
        self.assertEqual(self.on_hand(self.table), 3)
        self.assertEqual(self.on_hand(self.wood), 1000 - 6)
        component = self.floor().workorder(self.key(order))["components"][0]
        self.assertEqual((component["used"], component["needed"]), (6, 6))
