# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.exceptions import UserError
from odoo.tests import Form, tagged

from .test_failure import FailureCommon, QualityMrpCommon


@tagged("post_install", "-at_install")
class TestCorrect(FailureCommon, QualityMrpCommon):
    """The quantity of an order that is done, of which a part failed."""

    def _made(self, quantity=10, failed=3, unit=None, tracking="none"):
        table = self.env["product.product"].create(
            {"name": "Table", "is_storable": True, "tracking": tracking}
        )
        self._bom(table).operation_ids.unlink()
        self._failing(table, picking_type_ids=[(6, 0, self.make.ids)])
        vals = {"product_id": table.id, "product_qty": quantity}
        if unit:
            vals["product_uom_id"] = unit.id
        order = self.env["mrp.production"].create(vals)
        order.action_confirm()
        lots = None
        if tracking != "none":
            names = "ABCDE" if tracking == "serial" else "A"
            order.lot_producing_ids = self.env["stock.lot"].create(
                [{"name": name, "product_id": table.id} for name in names]
            )
            order.qty_producing = quantity
            order._set_qty_producing()
            order._pan_sync_checks()
            lots = {"A": failed} if tracking == "lot" else {"B": 1}
        self._fail(order.pan_check_ids, 0 if lots else failed, lots)
        order.with_user(self.operator).button_mark_done()
        self.assertEqual(order.state, "done")
        order.is_locked = False
        return order, table

    def _change(self, order, quantity, form):
        if not form:
            order.qty_producing = quantity
            return
        with Form(order.with_user(self.planner)) as screen:
            screen.qty_producing = quantity

    def test_units(self):
        for form in (False, True):
            order, table = self._made()
            for quantity in (9, 12, 3):
                self._change(order, quantity, form)
                good = {"Stock": quantity - 3} if quantity > 3 else {}
                self._stock(table, Rejected=3, **good)
                self.assertEqual(order.qty_produced, quantity)
            with self.assertRaisesRegex(UserError, "3 Units failed"):
                self._change(order, 2, form)

    def test_dozens(self):
        dozen = self.env.ref("uom.product_uom_dozen")
        for form in (False, True):
            order, table = self._made(2, 3, dozen)
            self._change(order, 1, form)
            self._stock(table, Stock=9, Rejected=3)
            self.assertEqual(order.qty_produced, 1)

    def test_lots(self):
        order, table = self._made(tracking="lot")
        self._change(order, 9, True)
        self.assertEqual(self._lots(table), {("Stock", "A"): 6, ("Rejected", "A"): 3})

    def test_serial_numbers(self):
        """One less is one of the good ones less."""
        order, table = self._made(5, tracking="serial")
        self._change(order, 4, False)
        found = self._lots(table)
        self.assertEqual(found.pop(("Rejected", "B")), 1)
        self.assertEqual(list(found.values()), [1, 1, 1])
        self.assertEqual({place for place, _lot in found}, {"Stock"})

    def test_all_failed(self):
        order, table = self._made(failed=0)
        self._change(order, 9, False)
        self._stock(table, Rejected=9)

    def test_nothing_failed(self):
        order = self._order(quantity=10)
        order.button_mark_done()
        order.sudo().is_locked = False
        order.sudo().qty_producing = 9
        self._stock(self.table, Stock=9)
