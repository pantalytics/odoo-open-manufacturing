# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.addons.pan_shop_floor.tests.concurrent import ConcurrentCase
from odoo.tests import tagged
from odoo.tools import mute_logger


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
            orders = env["mrp.production"].create(
                [{"product_id": product.id, "product_qty": 5}] * 2
            )
            orders.action_confirm()
            self.workorders = orders.workorder_ids.ids
            self.rest = center.id, product.id, bom.id

    def clean(self):
        with self.transaction() as env:
            center, product, bom = self.rest
            sql = env.cr.execute
            sql("DELETE FROM pan_shop_floor_op WHERE uid LIKE %s", [f"{self.name}%"])
            changes = env["pan.plm.change"].search([("bom_id", "=", bom)])
            boms = changes.new_bom_id | changes.bom_id
            sql(
                "UPDATE pan_plm_change SET new_bom_id = NULL, state = 'draft' WHERE bom_id = %s",
                [bom],
            )
            env.invalidate_all()
            changes.unlink()
            sql("DELETE FROM mrp_workorder WHERE workcenter_id = %s", [center])
            sql("DELETE FROM stock_move WHERE product_id = %s", [product])
            sql("DELETE FROM mrp_production WHERE product_id = %s", [product])
            env.invalidate_all()
            boms.unlink()
            env["product.product"].browse(product).active = False
            env["mrp.workcenter"].browse(center).active = False

    @mute_logger("odoo.sql_db", "odoo.service.model")
    def test_two_operators_at_once(self):
        """At two orders of one bill of materials: one change with both."""

        def suggest(number):
            op = {
                "uid": f"{self.name} {number}",
                "kind": "suggest",
                "workorder": self.workorders[number],
                "what": "new",
                "title": f"Step {number}",
            }
            return lambda env: env["pan.shop.floor"].run([op])["results"][0]

        results = self.together(suggest(0), suggest(1))
        self.assertEqual([r.get("ok") for r in results], [True, True], results)
        with self.transaction() as env:
            change = env["pan.plm.change"].search([("bom_id", "=", self.rest[2])])
            self.assertEqual(len(change), 1)
            self.assertEqual(
                set(change.suggestion_ids.mapped("name")), {"Step 0", "Step 1"}
            )
