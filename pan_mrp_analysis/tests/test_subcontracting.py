# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import Command, fields
from odoo.tests import tagged

from .common import AnalysisCommon


@tagged("post_install", "-at_install")
class TestAnalysisSubcontracting(AnalysisCommon):
    """Only with mrp_subcontracting and purchase_stock, which this module does not need: the run `all` of
    tools/ci_test.sh has them. A table takes 2 wood of 3.00; the order says 10.00 a table in a currency where 1.00 is 2.00
    of the company, so a table is 6.00 + 20.00."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        known = cls.env["stock.move"]._fields
        cls.there = {"is_subcontract", "purchase_line_id"} <= known.keys()
        if not cls.there:
            return
        cls.maker = cls.env["res.partner"].create({"name": "Maker"})
        cls.currency = cls.env["res.currency"].create({"name": "PAN", "symbol": "P"})
        cls.currency.rate_ids = [Command.create({"name": "2020-01-01", "rate": 0.5})]
        cls._stock(cls.wood, cls.maker.property_stock_subcontractor)

    def _receive(self, quantity=4, price=10, method="average", unit=None):
        """An order of a table that is received. Gives its line and the manufacturing order."""
        table = self._product(
            f"Table {method}",
            standard_price=50,
            purchase_method="purchase",
            supplier_taxes_id=False,
            categ_id=self.env["product.category"]
            .create({"name": method, "property_cost_method": method})
            .id,
        )
        self._bom(
            table,
            self.wood,
            self.saw,
            type="subcontract",
            subcontractor_ids=[Command.link(self.maker.id)],
            operation_ids=False,
        )
        purchase = self.env["purchase.order"].create(
            {
                "partner_id": self.maker.id,
                "currency_id": self.currency.id,
                "order_line": [
                    Command.create(
                        {
                            "product_id": table.id,
                            "product_qty": quantity,
                            "product_uom_id": (unit or table.uom_id).id,
                            "price_unit": price,
                        }
                    )
                ],
            }
        )
        purchase.button_confirm()
        receipt = purchase.picking_ids
        receipt.move_ids.quantity = receipt.move_ids.product_uom_qty
        receipt.move_ids.picked = True
        receipt.button_validate()
        order = receipt.move_ids.move_orig_ids.production_id
        self.assertEqual(order.state, "done")
        return purchase.order_line, order

    def _bill(self, line, quantity, price, move_type="in_invoice"):
        bill = self.env["account.move"].create(
            {
                "move_type": move_type,
                "partner_id": self.maker.id,
                "currency_id": self.currency.id,
                "invoice_date": fields.Date.today(),
                "invoice_line_ids": [
                    Command.create(
                        {
                            "product_id": line.product_id.id,
                            "quantity": quantity,
                            "product_uom_id": line.product_uom_id.id,
                            "price_unit": price,
                            "tax_ids": False,
                            "purchase_line_id": line.id,
                        }
                    )
                ],
            }
        )
        bill.action_post()
        return bill

    def _finished(self, order):
        return order.move_finished_ids.filtered(
            lambda m: m.product_id == order.product_id
        )

    def _expect(self, order, subcontracting, total, unit, value=None):
        """The total is what the product is worth, unless that is said to differ."""
        line = self._line(order)
        self.assertAlmostEqual(line.subcontracting_cost, subcontracting)
        self.assertAlmostEqual(line.total_cost, total)
        self.assertAlmostEqual(line.unit_cost, unit)
        self.assertAlmostEqual(
            self._finished(order).value, total if value is None else value
        )
        return line

    def test_billed_at_another_price(self):
        """4 tables: wood 24.00. Ordered at 80.00, billed at 4 x 15.00 x 2 = 120.00."""
        if not self.there:
            return
        for method in ("average", "fifo"):
            line, order = self._receive(method=method)
            self._expect(order, 80, 104, 26)
            self._bill(line, 4, 15)
            row = self._expect(order, 120, 144, 36)
            self.assertAlmostEqual(row.unit_subcontracting_cost, 30)
            self.assertAlmostEqual(row.unit_component_cost, 6)

    def test_billed_for_less(self):
        """4 x 7.00 x 2 = 56.00."""
        if not self.there:
            return
        line, order = self._receive()
        self._bill(line, 4, 7)
        self._expect(order, 56, 80, 20)

    def test_nothing_agreed(self):
        """Ordered at nothing, billed at 120.00."""
        if not self.there:
            return
        line, order = self._receive(price=0)
        self._expect(order, 0, 24, 6)
        self._bill(line, 4, 15)
        self._expect(order, 120, 144, 36)

    def test_billed_in_parts(self):
        """1 of 4 at 15.00 leaves 3 at the 10.00 of the order: 30 + 60 = 90. The other 3 at 12.00: 30 + 72 = 102."""
        if not self.there:
            return
        line, order = self._receive()
        self._bill(line, 1, 15)
        self._expect(order, 90, 114, 28.5)
        self._bill(line, 3, 12)
        self._expect(order, 102, 126, 31.5)

    def test_credit_note(self):
        """All credited is the price of the order again, and billed anew at 11.00 is 88.00."""
        if not self.there:
            return
        line, order = self._receive()
        self._bill(line, 4, 15)
        self._bill(line, 4, 15, "in_refund")
        self._expect(order, 80, 104, 26)
        self._bill(line, 4, 11)
        self._expect(order, 88, 112, 28)

    def test_credit_note_for_a_part(self):
        """4 at 15.00 less 1 at 15.00: 3 at 30.00 and 1 at the 20.00 of the order = 110."""
        if not self.there:
            return
        line, order = self._receive()
        self._bill(line, 4, 15)
        self._bill(line, 1, 15, "in_refund")
        self._expect(order, 110, 134, 33.5)

    def test_billed_before_it_came(self):
        """The bill of 15.00 is known at the receipt already, and counts once."""
        if not self.there:
            return
        line, _order = self._receive()
        purchase = line.order_id.copy()
        purchase.button_confirm()
        self._bill(purchase.order_line, 4, 15)
        receipt = purchase.picking_ids
        receipt.move_ids.quantity = 4
        receipt.move_ids.picked = True
        receipt.button_validate()
        order = receipt.move_ids.move_orig_ids.production_id
        self._expect(order, 120, 144, 36)

    def test_dozens(self):
        """2 dozen: wood 144.00, 24 x 20.00 = 480.00 ordered and 24 x 30.00 = 720.00 billed."""
        if not self.there:
            return
        dozen = self.env.ref("uom.product_uom_dozen")
        line, order = self._receive(2, 120, unit=dozen)
        self._expect(order, 480, 624, 26)
        self._bill(line, 2, 180)
        self._expect(order, 720, 864, 36)

    def test_order_in_dozens(self):
        """The same where the order itself is in dozens. Odoo values that move at the cost of 2 tables instead of 24. And
        without a price of the subcontractor it does take 24."""
        if not self.there:
            return
        self.env["ir.config_parameter"].set_param("stock.propagate_uom", "1")
        dozen = self.env.ref("uom.product_uom_dozen")
        line, order = self._receive(2, 120, unit=dozen)
        self.assertEqual(order.product_uom_id, dozen)
        self._expect(order, 480, 624, 26, value=52)
        self._bill(line, 2, 180)
        self._expect(order, 720, 864, 36, value=72)
        line, order = self._receive(2, 0, unit=dozen)
        self._expect(order, 0, 144, 6)
        self._bill(line, 2, 180)
        self._expect(order, 720, 864, 36, value=72)

    def test_standard_price(self):
        """The table is 50.00 whatever it cost; the analysis has what it cost."""
        if not self.there:
            return
        line, order = self._receive(method="standard")
        self._expect(order, 80, 104, 26, value=200)
        self._bill(line, 4, 15)
        self._expect(order, 120, 144, 36, value=240)

    def test_typed_value(self):
        """A value somebody typed is not what the subcontractor asks."""
        if not self.there:
            return
        _line, order = self._receive()
        self.env["product.value"].create(
            {"move_id": self._finished(order).id, "value": 500}
        )
        self._expect(order, 80, 104, 26, value=500)

    def test_landed_cost(self):
        """10.00 of freight is on the table and not of the subcontractor, before a bill and after it."""
        if not self.there or "stock.landed.cost" not in self.env:
            return
        line, order = self._receive()
        freight = self._product("Freight", type="service", is_storable=False)
        landed = self.env["stock.landed.cost"].create(
            {
                "picking_ids": [Command.set(line.move_ids.picking_id.ids)],
                "cost_lines": [
                    Command.create(
                        {
                            "product_id": freight.id,
                            "price_unit": 10,
                            "split_method": "equal",
                        }
                    )
                ],
            }
        )
        landed.compute_landed_cost()
        landed.button_validate()
        self._expect(order, 80, 104, 26, value=114)
        self._bill(line, 4, 15)
        self._expect(order, 120, 144, 36, value=154)
