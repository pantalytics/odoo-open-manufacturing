# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.tests import tagged
from odoo.tools import mute_logger

from .concurrent import ConcurrentCase


@tagged("post_install", "-at_install")
class TestConcurrent(ConcurrentCase):
    def setUp(self):
        super().setUp()
        self.addCleanup(self.clean)
        with self.transaction() as env:
            center = env["mrp.workcenter"].create({"name": self.name})
            product = env["product.product"].create({"name": self.name})
            bom = env["mrp.bom"].create(
                {
                    "product_tmpl_id": product.product_tmpl_id.id,
                    "operation_ids": [
                        (0, 0, {"name": "a", "workcenter_id": center.id})
                    ],
                }
            )
            order = env["mrp.production"].create(
                {"product_id": product.id, "product_qty": 5}
            )
            order.action_confirm()
            self.order, self.workorder = order.id, order.workorder_ids.id
            self.rest = center.id, product.id, bom.id

    def clean(self):
        with self.transaction() as env:
            center, product, bom = self.rest
            sql = env.cr.execute
            sql("DELETE FROM pan_shop_floor_op WHERE uid LIKE %s", [f"{self.name}%"])
            sql(
                "DELETE FROM mrp_workcenter_productivity WHERE workcenter_id = %s",
                [center],
            )
            sql("DELETE FROM mrp_workorder WHERE workcenter_id = %s", [center])
            sql(
                "DELETE FROM stock_move_line WHERE product_id = %s",
                [product],
            )
            sql("DELETE FROM stock_move WHERE product_id = %s", [product])
            sql("DELETE FROM mrp_production WHERE product_id = %s", [product])
            env["mrp.bom"].browse(bom).unlink()
            env["product.product"].browse(product).active = False
            env["mrp.workcenter"].browse(center).active = False

    def _tap(self, kind, number, **values):
        op = {
            "uid": f"{self.name} {number}",
            "kind": kind,
            "workorder": self.workorder,
            **values,
        }
        return lambda env: env["pan.shop.floor"].run([op])["results"][0]

    @mute_logger("odoo.sql_db", "odoo.service.model")
    def test_same_tap_twice_at_once(self):
        """The tablet gave up and sent it again while the first was still busy."""
        results = self.together(self._tap("start", 1), self._tap("start", 1))
        self.assertEqual([r["ok"] for r in results], [True, True], results)
        self.assertEqual(sum(bool(r.get("again")) for r in results), 1)
        with self.transaction() as env:
            workorder = env["mrp.workorder"].browse(self.workorder)
            self.assertEqual(len(workorder.time_ids), 1)

    @mute_logger("odoo.sql_db", "odoo.service.model")
    def test_two_press_done(self):
        results = self.together(
            self._tap("done", 1, qty=5, seen=0), self._tap("done", 2, qty=3, seen=0)
        )
        self.assertEqual(sorted(r["ok"] for r in results), [False, True], results)

    @mute_logger("odoo.sql_db", "odoo.service.model")
    def test_two_amounts(self):
        results = self.together(
            self._tap("amount", 1, qty=2, seen=0),
            self._tap("amount", 2, qty=3, seen=0),
        )
        codes = sorted(r.get("code", "ok") for r in results)
        self.assertEqual(codes, ["changed", "ok"], results)

    @mute_logger("odoo.sql_db", "odoo.service.model")
    def test_same_component_added_twice_at_once(self):
        with self.transaction() as env:
            screw = env["product.product"].create({"name": f"{self.name} screw"}).id
        add = self._tap("add_component", 1, product=screw, qty=4)
        try:
            results = self.together(add, add)
            self.assertEqual([r["ok"] for r in results], [True, True], results)
            with self.transaction() as env:
                moves = env["stock.move"].search([("product_id", "=", screw)])
                self.assertEqual(moves.mapped("quantity"), [4])
        finally:
            with self.transaction() as env:
                for table in ("stock_move_line", "stock_move"):
                    env.cr.execute(
                        f"DELETE FROM {table} WHERE product_id = %s", [screw]
                    )
                env["product.product"].browse(screw).active = False

    @mute_logger("odoo.sql_db", "odoo.service.model")
    def test_undone_while_somebody_closes(self):
        """Either it is closed with 5 made, or open with nothing done: never something in between."""
        with self.transaction() as env:
            done = self._tap("done", 1, qty=5, seen=0)(env)
            self.assertTrue(done["ok"], done)
        results = self.together(self._tap("undo_done", 2), self._tap("close", 3))
        self.assertEqual(sorted(r["ok"] for r in results), [False, True], results)
        with self.transaction() as env:
            order = env["mrp.production"].browse(self.order)
            made = sum(order.move_finished_ids.filtered("picked").mapped("quantity"))
            got = (order.state == "done", order.workorder_ids.state == "done", made)
            self.assertIn(got, [(True, True, 5), (False, False, 0)])

    @mute_logger("odoo.sql_db", "odoo.service.model")
    def test_two_close_an_order_without_work_orders(self):
        with self.transaction() as env:
            order = env["mrp.production"].browse(self.order)
            order.workorder_ids.unlink()
        results = self.together(
            *[
                self._tap("close", n, workorder=f"mo-{self.order}", qty=5)
                for n in (1, 2)
            ]
        )
        self.assertEqual(sorted(r["ok"] for r in results), [False, True], results)
        with self.transaction() as env:
            order = env["mrp.production"].browse(self.order)
            self.assertEqual((order.state, order.qty_produced), ("done", 5))

    @mute_logger("odoo.sql_db", "odoo.service.model")
    def test_guesses_at_once(self):
        """Eight wrong PINs in eight requests at the same moment count as eight."""
        with self.transaction() as env:
            employee = env["hr.employee"].create({"name": self.name, "pin": "7391"}).id
            before = env["pan.shop.floor.try"]._of(env.user)
            before.write({"count": 0, "until": False})

        def guess(env):
            return env["pan.shop.floor"].sign_in(employee_id=employee, pin="0000")

        try:
            results = self.together(*[guess] * 8)
            self.assertFalse(any(r["ok"] for r in results), results)
            with self.transaction() as env:
                tries = env["pan.shop.floor.try"]._of(
                    env["hr.employee"].browse(employee)
                )
                self.assertEqual(tries.count, 5, "after five it only waits")
                right = env["pan.shop.floor"].sign_in(employee_id=employee, pin="7391")
                self.assertIn("wait", right)
        finally:
            with self.transaction() as env:
                env.cr.execute(
                    "DELETE FROM pan_shop_floor_try WHERE employee_id = %s OR user_id = %s",
                    [employee, env.uid],
                )
                env["hr.employee"].browse(employee).active = False

    @mute_logger("odoo.sql_db", "odoo.service.model")
    def test_the_last_of_a_lot_at_once(self):
        """Two orders, 5 left of the lot, both scan 5: one has them, the other is told."""
        with self.transaction() as env:
            glue = env["product.product"].create(
                {"name": self.name, "is_storable": True, "tracking": "lot"}
            )
            lot = env["stock.lot"].create({"name": self.name, "product_id": glue.id})
            stock = env["stock.warehouse"].search([], limit=1).lot_stock_id
            env["stock.quant"]._update_available_quantity(glue, stock, 5, lot_id=lot)
            env["mrp.bom"].browse(self.rest[2]).bom_line_ids = [
                (0, 0, {"product_id": glue.id, "product_qty": 1})
            ]
            orders = env["mrp.production"].create(
                [{"product_id": self.rest[1], "product_qty": 5} for _n in range(2)]
            )
            orders.action_confirm()
            taps = [(o.workorder_ids.id, o.move_raw_ids.id) for o in orders]
            glue = glue.id
        try:
            results = self.together(
                *[
                    self._tap(
                        "component",
                        f"lot {move}",
                        workorder=workorder,
                        move=move,
                        qty=5,
                        seen=0,
                        lot=self.name,
                    )
                    for workorder, move in taps
                ]
            )
            codes = sorted(r.get("code", "ok") for r in results)
            self.assertEqual(codes, ["ask", "ok"], results)
        finally:
            with self.transaction() as env:
                for table in ("stock_move_line", "stock_move", "stock_quant"):
                    env.cr.execute(f"DELETE FROM {table} WHERE product_id = %s", [glue])
                env.cr.execute("DELETE FROM mrp_bom_line WHERE product_id = %s", [glue])
                env["product.product"].browse(glue).active = False
