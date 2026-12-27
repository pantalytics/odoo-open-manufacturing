# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from datetime import date

from freezegun import freeze_time

from odoo import Command
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
@freeze_time("2026-12-01 09:00:00")
class TestForecast(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.warehouse = cls.env["stock.warehouse"].search(
            [("company_id", "=", cls.env.company.id)], limit=1
        )
        cls.area = cls.env["mrp.area"].create(
            {
                "name": "Forecast",
                "warehouse_id": cls.warehouse.id,
                "location_id": cls.warehouse.lot_stock_id.id,
                "estimate_demand_and_other_sources_strat": "ignore_overlapping",
            }
        )
        cls.unit = cls.env.ref("uom.product_uom_unit")
        cls.kg = cls.env.ref("uom.product_uom_kgm")
        cls.gram = cls.env.ref("uom.product_uom_gram")
        cls.vendor = cls.env["res.partner"].create(
            {"name": "Vendor", "group_rfq": "day"}
        )
        # A table is a top and a frame; a frame is 4 tubes and 250 g of paint, which is kept in kg.
        cls.table = cls._product("Table", 20, minimum=50, safety=10)
        cls.frame = cls._product("Frame", 30, multiple=25)
        cls.top = cls._product("Top", 15, minimum=100, delay=14)
        cls.tube = cls._product("Tube", 100, minimum=500, safety=50, delay=7)
        cls.paint = cls._product("Paint", 5, uom=cls.kg, delay=3)
        cls._bom(cls.table, 5, [(cls.top, 1, cls.unit), (cls.frame, 1, cls.unit)])
        cls._bom(cls.frame, 3, [(cls.tube, 4, cls.unit), (cls.paint, 250, cls.gram)])

    @classmethod
    def _product(
        cls, name, stock, minimum=0, multiple=1, safety=0, uom=None, delay=None
    ):
        route = (
            "mrp.route_warehouse0_manufacture"
            if delay is None
            else "purchase_stock.route_warehouse0_buy"
        )
        product = cls.env["product.product"].create(
            {
                "name": name,
                "is_storable": True,
                "uom_id": (uom or cls.unit).id,
                "route_ids": [Command.set(cls.env.ref(route).ids)],
                "seller_ids": []
                if delay is None
                else [Command.create({"partner_id": cls.vendor.id, "delay": delay})],
            }
        )
        if stock:
            cls.env["stock.quant"]._update_available_quantity(
                product, cls.warehouse.lot_stock_id, stock
            )
        cls.env["product.mrp.area"].create(
            {
                "mrp_area_id": cls.area.id,
                "product_id": product.id,
                "mrp_minimum_order_qty": minimum,
                "mrp_qty_multiple": multiple,
                "mrp_minimum_stock": safety,
                "group_estimate_days": 366,
            }
        )
        return product

    @classmethod
    def _bom(cls, product, days, lines, **values):
        return cls.env["mrp.bom"].create(
            {
                "product_tmpl_id": product.product_tmpl_id.id,
                "produce_delay": days,
                "bom_line_ids": [
                    Command.create(
                        {
                            "product_id": part.id,
                            "product_qty": qty,
                            "product_uom_id": uom.id,
                        }
                    )
                    for part, qty, uom in lines
                ],
                **values,
            }
        )

    def _forecast(self, product, first, last, qty):
        self.env["stock.demand.estimate"].create(
            {
                "product_id": product.id,
                "location_id": self.warehouse.lot_stock_id.id,
                "manual_date_from": first,
                "manual_date_to": last,
                "product_uom_qty": qty,
            }
        )

    def _run(self):
        self.env["mrp.multi.level"].create(
            {"mrp_area_ids": self.area.ids}
        ).run_mrp_multi_level()
        self.env.invalidate_all()
        return self.env["mrp.planned.order"].search(
            [("mrp_area_id", "=", self.area.id)]
        )

    def _amounts(self, orders):
        """Per product what is proposed, by the day it has to be there."""
        found = {}
        for order in orders.sorted("due_date"):
            found.setdefault(order.product_id, []).append(
                (order.due_date, round(order.mrp_qty, 3))
            )
        return found

    def _three_months(self):
        self._forecast(self.table, date(2027, 1, 1), date(2027, 1, 31), 100)
        self._forecast(self.table, date(2027, 2, 1), date(2027, 2, 28), 120)
        self._forecast(self.table, date(2027, 3, 1), date(2027, 3, 31), 80)

    def test_two_levels(self):
        """Every amount is worked out by hand in the comments."""
        self._three_months()
        self.assertEqual(
            self._amounts(self._run()),
            {
                # 100 + 10 safety - 20 in stock, then the forecast itself
                self.table: [
                    (date(2027, 1, 1), 90),
                    (date(2027, 2, 1), 120),
                    (date(2027, 3, 1), 80),
                ],
                # 5 days earlier, per 25: 90 - 30 is 60, 15 left; 105, 20 left; 60
                self.frame: [
                    (date(2026, 12, 27), 75),
                    (date(2027, 1, 27), 125),
                    (date(2027, 2, 24), 75),
                ],
                # at least 100: 90 - 15 is 75, 25 left; 95, 5 left; 75
                self.top: [
                    (date(2026, 12, 27), 100),
                    (date(2027, 1, 27), 100),
                    (date(2027, 2, 24), 100),
                ],
                # 3 days before the frames, at least 500, 50 stay: 300 + 50 - 100; 500 + 50 - 300; 300 + 50 - 300
                self.tube: [
                    (date(2026, 12, 24), 500),
                    (date(2027, 1, 24), 500),
                    (date(2027, 2, 21), 500),
                ],
                # 75 frames of 250 g is 18.75 kg, 5 in stock; 125 is 31.25
                self.paint: [
                    (date(2026, 12, 24), 13.75),
                    (date(2027, 1, 24), 31.25),
                    (date(2027, 2, 21), 18.75),
                ],
            },
        )

    def test_orders(self):
        """The proposals become orders of the same amounts, and the next run asks for nothing more."""
        self._three_months()
        planned = self._run()
        amounts = self._amounts(planned)
        self.env["mrp.inventory.procure"].with_context(
            active_model="mrp.planned.order", active_ids=planned.ids
        ).create({}).make_procurement()
        for product in self.table | self.frame:
            orders = self.env["mrp.production"].search(
                [("product_id", "=", product.id)], order="date_finished"
            )
            self.assertEqual(
                [(o.date_finished.date(), o.product_qty) for o in orders],
                amounts[product],
            )
        for product in self.top | self.tube | self.paint:
            lines = self.env["purchase.order.line"].search(
                [("product_id", "=", product.id)], order="date_planned"
            )
            self.assertEqual(
                [(li.date_planned.date(), li.product_uom_qty) for li in lines],
                amounts[product],
            )
        self.assertFalse(self._run())

    def test_unit_of_the_bom(self):
        """A bill of materials per dozen, with a kit in it that has grams too."""
        dozen = self.env.ref("uom.product_uom_dozen")
        glue = self._product("Glue", 0, uom=self.kg, delay=1)
        kit = self._product("Kit", 0)
        chair = self._product("Chair", 0)
        self._bom(kit, 0, [(glue, 40, self.gram)], type="phantom")
        self._bom(
            chair,
            0,
            [(kit, 1, dozen), (self.paint, 600, self.gram)],
            product_uom_id=dozen.id,
        )
        self._forecast(chair, date(2027, 1, 1), date(2027, 1, 31), 60)
        amounts = self._amounts(self._run())
        # 60 chairs are 5 dozen: 60 kits of 40 g, and 5 times 600 g with 5 kg in stock
        self.assertEqual(amounts[glue], [(date(2027, 1, 1), 2.4)])
        self.assertNotIn(self.paint, amounts)
