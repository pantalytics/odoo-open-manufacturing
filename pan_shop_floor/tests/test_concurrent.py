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
