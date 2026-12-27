# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from collections import Counter

from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import PlmCommon


@tagged("post_install", "-at_install")
class TestOrders(PlmCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.dust = cls.env["product.product"].create(
            {"name": "Dust", "is_storable": True}
        )
        cls.stock = (
            cls.env["stock.warehouse"]
            .search([("company_id", "=", cls.env.company.id)], limit=1)
            .lot_stock_id
        )
        for product in (cls.wood, cls.screw, cls.glue):
            cls.env["stock.quant"]._update_available_quantity(product, cls.stock, 1000)
        cls.bom.product_qty = 2  # two tables of 4 wood and 8 screws

    def _order(self, quantity=6, confirm=True, **vals):
        order = self.env["mrp.production"].create(
            {
                "product_id": self.table.id,
                "product_qty": quantity,
                "bom_id": self.bom.id,
                **vals,
            }
        )
        if confirm:
            order.action_confirm()
            order.action_assign()
        return order

    def _next(self):
        """Less wood, no screws but glue, dust comes out, Drill goes and Sand comes."""
        change = self._change()
        new = change.new_bom_id
        self._line(new, self.wood).product_qty = 3
        self._line(new, self.screw).unlink()
        new.operation_ids[1].unlink()
        new.write(
            {
                "operation_ids": [
                    (0, 0, {"name": "Sand", "workcenter_id": self.saw.id})
                ],
                "bom_line_ids": [
                    (0, 0, {"product_id": self.glue.id, "product_qty": 1})
                ],
                "byproduct_ids": [
                    (0, 0, {"product_id": self.dust.id, "product_qty": 5})
                ],
            }
        )
        change.stage_id = self.ready
        change.action_apply()
        return change

    def _needs(self, order):
        """What it is going to take and make, counted from its moves."""
        moves = (order.move_raw_ids | order.move_finished_ids).filtered(
            lambda m: m.state != "cancel"
        )
        count = Counter()
        for move in moves:
            sign = 1 if move.raw_material_production_id else -1
            count[move.product_id.name] += sign * move.product_uom_qty
        return {name: round(qty, 4) for name, qty in count.items()}

    def _reserved(self, product):
        return sum(
            self.env["stock.quant"]
            .search(
                [("product_id", "=", product.id), ("location_id", "=", self.stock.id)]
            )
            .mapped("reserved_quantity")
        )

    def _expected(self, tables):
        """By hand: per two tables 3 wood and 1 glue, and 5 dust besides."""
        half = tables / 2
        return {
            "Wood": 3 * half,
            "Glue": 1 * half,
            "Dust": -5 * half,
            "Table": -tables,
        }

    def test_offered_and_moved(self):
        draft = self._order(confirm=False)
        confirmed, odd = self._order(), self._order(quantity=3)
        self.assertEqual(self._needs(confirmed)["Screw"], 24)
        self.assertEqual(self._reserved(self.wood), 4 * 3 + 4 * 1.5)
        change = self._next()
        orders = draft | confirmed | odd
        self.assertEqual(orders.bom_id, self.bom, "never by themselves")
        self.assertEqual(change.old_order_count, 3)
        listed = self.env["mrp.production"].search(change.action_old_orders()["domain"])
        self.assertEqual(listed, listed | orders)
        confirmed.with_user(self.operator).action_pan_new_version()
        self.assertEqual(change.old_order_count, 2)
        self.assertEqual((draft | odd).bom_id, self.bom)
        (draft | odd).action_pan_new_version()
        self.env.flush_all()
        self.env.invalidate_all()
        self.assertEqual(change.old_order_count, 0)
        for order, tables in ((draft, 6), (confirmed, 6), (odd, 3)):
            self.assertEqual(order.bom_id, change.new_bom_id)
            self.assertEqual(order.product_qty, tables)
            self.assertEqual(self._needs(order), self._expected(tables))
            self.assertEqual(
                sorted(order.workorder_ids.mapped("name")), ["Cut", "Sand"]
            )
        self.assertEqual((draft.state, confirmed.state), ("draft", "confirmed"))
        # Nothing stays reserved for what is not needed any more.
        self.assertEqual(self._reserved(self.screw), 0)
        self.assertEqual(self._reserved(self.wood), 3 * 3 + 3 * 1.5)
        self.assertEqual(self._reserved(self.glue), 3 + 1.5)

    def test_made_with_it(self):
        """What is booked after it is what the new version says."""
        order = self._order()
        self._next()
        order.action_pan_new_version()
        order.qty_producing = 6
        order._set_qty_producing()
        order.move_raw_ids.picked = True
        order.button_mark_done()
        self.assertEqual(order.state, "done")
        there = {
            product.name: sum(
                self.env["stock.quant"]
                .search(
                    [
                        ("product_id", "=", product.id),
                        ("location_id", "=", self.stock.id),
                    ]
                )
                .mapped("quantity")
            )
            for product in (self.wood, self.screw, self.glue, self.table, self.dust)
        }
        self.assertEqual(
            there,
            {"Wood": 991, "Screw": 1000, "Glue": 997, "Table": 6, "Dust": 15},
        )

    def test_started_ones_stay(self):
        started, picked, producing, waits = (self._order() for _n in range(4))
        started.workorder_ids[0].button_start()
        started.workorder_ids[0].button_pending()
        picked.move_raw_ids[0].move_line_ids.picked = True
        producing.qty_producing = 1
        scrapped = self._order()
        self.env["stock.scrap"].create(
            {
                "product_id": self.wood.id,
                "scrap_qty": 1,
                "production_id": scrapped.id,
                "company_id": scrapped.company_id.id,
                "location_id": self.stock.id,
            }
        ).do_scrap()
        change = self._next()
        self.assertEqual(change.old_order_count, 1)
        stay = started | picked | producing | scrapped
        before = {order: self._needs(order) for order in stay}
        for order in stay:
            with self.assertRaises(UserError):
                order.action_pan_new_version()
        answer = (stay | waits).action_pan_new_version()
        self.assertEqual(answer["tag"], "display_notification")
        for order in stay:
            self.assertIn(order.name, answer["params"]["message"])
            self.assertEqual(order.bom_id, self.bom)
            self.assertEqual(self._needs(order), before[order])
        self.assertEqual(waits.bom_id, change.new_bom_id)

    def test_older_than_the_last(self):
        """From the first version to the third."""
        order = self._order()
        self._next()
        self.bom = self.bom._pan_now()
        change = self._change()
        self._line(change.new_bom_id, self.wood).product_qty = 7
        change.stage_id = self.ready
        change.action_apply()
        self.assertEqual(change.old_order_count, 1)
        order.action_pan_new_version()
        self.assertEqual(order.bom_id.pan_version, 3)
        self.assertEqual(self._needs(order)["Wood"], 21)

    def test_planned_again(self):
        order = self._order()
        order.button_plan()
        self.assertTrue(order.is_planned)
        self._next()
        order.action_pan_new_version()
        self.assertTrue(all(order.workorder_ids.mapped("date_start")))

    def test_components_picked_first(self):
        """In two steps the transfer brings what the new version needs, and one that was done keeps the order."""
        warehouse = self.env["stock.warehouse"].search(
            [("lot_stock_id", "=", self.stock.id)]
        )
        warehouse.manufacture_steps = "pbm"
        waits, brought = self._order(), self._order()
        picking = brought.picking_ids
        self.assertEqual(len(picking), 1)
        picking.move_ids.picked = True
        picking.button_validate()
        self.assertEqual(picking.state, "done")
        self._next()
        self.assertEqual(brought.pan_keeps_version, "Components picked")
        waits.action_pan_new_version()
        self.assertEqual(self._needs(waits), self._expected(6))
        coming = Counter()
        for move in waits.picking_ids.move_ids.filtered(lambda m: m.state != "cancel"):
            coming[move.product_id.name] += move.product_uom_qty
        self.assertEqual({k: v for k, v in coming.items() if v}, {"Wood": 9, "Glue": 3})
