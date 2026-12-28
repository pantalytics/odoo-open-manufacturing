# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import random
from datetime import datetime

from odoo import Command
from odoo.tests import new_test_user, tagged

from .common import AnalysisCommon


@tagged("post_install", "-at_install")
class TestAnalysis(AnalysisCommon):
    def test_one_order(self):
        """5 tables: 10 wood of 3.00 and an hour and a half of the saw, where two people overlap half an hour."""
        order = self._order(5)
        self._time(order.workorder_ids, 0, 1)
        self._time(order.workorder_ids, 0.5, 1.5)
        self.assertFalse(self._line(order).exists(), "it is not done")
        self._close(order)
        line = self._compare(order)
        self.assertAlmostEqual(line.component_cost, 30)
        self.assertAlmostEqual(line.operation_cost, 90)
        self.assertAlmostEqual(line.total_cost, 120)
        self.assertAlmostEqual(line.unit_cost, 24)
        self.assertAlmostEqual(line.unit_component_cost, 6)
        self.assertAlmostEqual(line.duration, 1.5)
        self.assertAlmostEqual(line.duration_expected, 50 / 60)
        self.assertAlmostEqual(line.unit_duration, 0.3)
        self.assertAlmostEqual(line.yield_rate, 100)
        self.assertAlmostEqual(order.move_finished_ids.value, line.total_cost)

    def test_corrected_afterwards(self):
        order = self._order(5)
        time = self._time(order.workorder_ids, 0, 1)
        self._close(order)
        time.date_end = time.date_start.replace(minute=time.date_start.minute)
        self._time(order.workorder_ids, 0, 2)
        self.assertAlmostEqual(self._compare(order).operation_cost, 120)

    def test_expected_time(self):
        self.bom.operation_ids.cost_mode = "estimated"
        order = self._order(5)
        self._time(order.workorder_ids, 0, 3)
        self._close(order)
        self.assertAlmostEqual(self._compare(order).operation_cost, 50)

    def test_other_units(self):
        """2 dozen tables from dozens of wood."""
        dozen = self.env.ref("uom.product_uom_dozen")
        self.bom.bom_line_ids.write({"product_uom_id": dozen.id, "product_qty": 0.25})
        order = self._order(2, product_uom_id=dozen.id)
        self._time(order.workorder_ids, 0, 1)
        self._close(order)
        line = self._compare(order)
        self.assertEqual(line.quantity_produced, 24)
        self.assertAlmostEqual(line.component_cost, 24 * 3 * 3)
        self.assertAlmostEqual(line.unit_component_cost, 9)

    def test_byproducts(self):
        """Two by-products take 20 and 5 percent."""
        self.bom.byproduct_ids = [
            Command.create(
                {
                    "product_id": self._product(name).id,
                    "product_qty": 1,
                    "cost_share": share,
                }
            )
            for name, share in (("Dust", 20), ("Chips", 5))
        ]
        order = self._order(5)
        self._time(order.workorder_ids, 0, 1)
        self._close(order)
        line = self._compare(order)
        self.assertAlmostEqual(line.byproduct_cost, 90 * 0.25)
        self.assertAlmostEqual(line.total_cost, 90 * 0.75)
        self.assertAlmostEqual(line.unit_component_cost, 30 * 0.75 / 5)
        self.assertAlmostEqual(line.unit_operation_cost, 60 * 0.75 / 5)

    def test_byproduct_not_made(self):
        """5 tables are 30.00 + 60.00. Of 20 and 5 percent only the 5 was made: 4.50, and 85.50 for the tables. The overview
        takes 25 percent."""
        self.bom.byproduct_ids = [
            Command.create(
                {
                    "product_id": self._product(name).id,
                    "product_qty": 1,
                    "cost_share": share,
                }
            )
            for name, share in (("Dust", 20), ("Chips", 5))
        ]
        for how in ("none", "cancelled"):
            order = self._order(5)
            self._time(order.workorder_ids, 0, 1)
            dust = order.move_byproduct_ids[0]
            self.assertEqual(dust.cost_share, 20)
            if how == "cancelled":
                dust._action_cancel()
            order.qty_producing = 5
            order._set_qty_producing()
            if how == "none":
                dust.quantity = 0
            order.with_context(skip_backorder=True).button_mark_done()
            line = self._line(order)
            self.assertAlmostEqual(line.byproduct_cost, 4.5)
            self.assertAlmostEqual(line.total_cost, 85.5)
            self.assertAlmostEqual(line.unit_cost, 17.1)
            self.assertAlmostEqual(line.unit_component_cost, 5.7)
            table = order.move_finished_ids.filtered(
                lambda m: m.product_id == self.table
            )
            self.assertAlmostEqual(table.value, line.total_cost)

    def test_backorder(self):
        """Each has what it used itself."""
        order = self._order(5)
        self._time(order.workorder_ids, 0, 1)
        rest = self._close(order, 3, backorder=True)
        self.assertEqual(rest.product_qty, 2)
        self._time(rest.workorder_ids, 2, 2.5)
        self._close(rest)
        for part, components, operations in ((order, 18, 60), (rest, 12, 30)):
            line = self._compare(part)
            self.assertAlmostEqual(line.component_cost, components)
            self.assertAlmostEqual(line.operation_cost, operations)
            self.assertAlmostEqual(line.yield_rate, 100)

    def test_yield(self):
        """3 of 5, and nothing follows."""
        order = self._order(5)
        self._close(order, 3)
        line = self._compare(order)
        self.assertEqual((line.quantity_demanded, line.quantity_produced), (5, 3))
        self.assertAlmostEqual(line.yield_rate, 60)

    def test_scrap(self):
        """Wood that was scrapped on the order, and a table afterwards: as in the overview, in no amount."""
        order = self._order(5)
        self._time(order.workorder_ids, 0, 1)
        self.env["stock.scrap"].create(
            {
                "product_id": self.wood.id,
                "scrap_qty": 4,
                "production_id": order.id,
                "location_id": self.stock.id,
            }
        ).action_validate()
        self._close(order)
        self.env["stock.scrap"].create(
            {
                "product_id": self.table.id,
                "scrap_qty": 1,
                "production_id": order.id,
                "location_id": self.stock.id,
            }
        ).action_validate()
        line = self._compare(order)
        self.assertAlmostEqual(line.component_cost, 30)
        self.assertEqual(line.quantity_produced, 5)

    def test_of_somebody_else(self):
        """Wood of a customer has no value."""
        customer = self.env["res.partner"].create({"name": "Customer"})
        order = self._order(5)
        order.move_raw_ids.move_line_ids.owner_id = customer
        self._close(order)
        self.assertAlmostEqual(self._compare(order).component_cost, 0)

    def test_subcontractor(self):
        """The overview leaves out what a subcontractor asks. The value of the product has it in, and so has the total."""
        order = self._order(5)
        order.extra_cost = 7
        self._time(order.workorder_ids, 0, 1)
        self._close(order)
        line = self._line(order)
        self.assertAlmostEqual(line.subcontracting_cost, 35)
        self.assertAlmostEqual(line.unit_subcontracting_cost, 7)
        self.assertAlmostEqual(line.total_cost, 30 + 60 + 35)
        self.assertAlmostEqual(line.total_cost, order.move_finished_ids.value)

    def test_random_orders(self):
        """Prices that do not come out even."""
        rnd = random.Random(19)
        thing = self._product("Screw", standard_price=0.0137)
        self._stock(thing, self.stock, 10000)
        self.bom.bom_line_ids = [
            Command.create({"product_id": thing.id, "product_qty": 7})
        ]
        self.wood.standard_price = 3.337
        self.bom.byproduct_ids = [
            Command.create(
                {
                    "product_id": self._product("Dust").id,
                    "product_qty": 1,
                    "cost_share": 33.33,
                }
            )
        ]
        for _turn in range(8):
            order = self._order(rnd.randint(2, 13))
            for _time in range(rnd.randint(0, 4)):
                start = rnd.randint(0, 40) / 7
                self._time(order.workorder_ids, start, start + rnd.random() * 3)
            self._close(order, rnd.choice([None, order.product_qty - 1]))
            self._compare(order)

    def test_group(self):
        """Of 1 table for 66.00 and 9 for 6.00 the cost of one is 12.00, not the 36.00 between them."""
        first, second = self._order(1), self._order(9)
        self._time(first.workorder_ids, 0, 1)
        self._close(first)
        self._close(second)
        second.workorder_ids.time_ids.unlink()
        Analysis = self.env["pan.mrp.analysis"]
        [(product, unit, component, total)] = Analysis._read_group(
            [("id", "in", (first | second).ids)],
            ["product_id"],
            ["unit_cost:avg", "unit_component_cost:avg", "total_cost:sum"],
        )
        self.assertEqual(product, self.table)
        self.assertAlmostEqual(total, 120)
        self.assertAlmostEqual(unit, 12)
        self.assertAlmostEqual(component, 6)

    def test_month(self):
        order = self._order(1)
        self._close(order)
        order.date_finished = datetime(2020, 2, 3)
        [(month, count)] = self.env["pan.mrp.analysis"]._read_group(
            [("id", "=", order.id)], ["date_finished:month"], ["__count"]
        )
        self.assertEqual((month, count), (datetime(2020, 2, 1), 1))

    def test_companies(self):
        """Each its own currency; together in that of the one you are in. And who is not in one sees nothing of it."""
        rate = self.env["res.currency"].create({"name": "PAN", "symbol": "P"})
        rate.rate_ids = [Command.create({"name": "2020-01-01", "rate": 4})]
        here = self.env.company
        there = self.env["res.company"].create(
            {"name": "There", "currency_id": rate.id}
        )
        self.env.user.company_ids += there
        first = self._order(5)
        self._close(first)
        first.workorder_ids.time_ids.unlink()
        env = self.env(context={"allowed_company_ids": there.ids})
        stock = (
            env["stock.warehouse"].search([("company_id", "=", there.id)], limit=1)
        ).lot_stock_id
        self.category.with_env(env).property_cost_method = "average"
        self.wood.with_env(env).standard_price = 20
        self._stock(self.wood.with_env(env), stock)
        second = env["mrp.production"].create(
            {
                "product_id": self.table.id,
                "product_qty": 5,
                "bom_id": False,
                "move_raw_ids": [
                    Command.create(
                        {
                            "product_id": self.wood.id,
                            "product_uom_qty": 10,
                            "product_uom": self.wood.uom_id.id,
                        }
                    )
                ],
            }
        )
        second.action_confirm()
        second.action_assign()
        self._close(second)
        line = self._compare(second)
        self.assertEqual((line.total_cost, line.currency_id), (200, rate))
        orders = [("id", "in", (first | second).ids)]
        both = self.env["pan.mrp.analysis"].with_context(
            allowed_company_ids=(here | there).ids
        )
        [(total, unit)] = both._read_group(
            orders, [], ["total_cost:sum_currency", "unit_cost:sum_currency"]
        )
        self.assertAlmostEqual(total, 30 + 200 / 4)
        self.assertAlmostEqual(unit, 80 / 10)
        user = new_test_user(self.env, "analysis", "mrp.group_mrp_user")
        self.assertEqual(
            self.env["pan.mrp.analysis"].with_user(user).search(orders).ids, first.ids
        )

    def test_opens_the_order(self):
        order = self._order(1)
        self._close(order)
        self.assertEqual(self._line(order).action_open_order()["res_id"], order.id)
