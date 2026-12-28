# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.exceptions import UserError
from odoo.tests import tagged
from odoo.tools import mute_logger

from .concurrent import ConcurrentCase


@tagged("post_install", "-at_install")
class TestConcurrent(ConcurrentCase):
    def setUp(self):
        super().setUp()
        self.addCleanup(self.clean)
        with self.transaction() as env:
            warehouse = env["stock.warehouse"].search([], limit=1)
            product = env["product.product"].create(
                {"name": self.name, "is_storable": True}
            )
            rejected = env["stock.location"].create(
                {"name": self.name, "location_id": warehouse.view_location_id.id}
            )
            self.rejected, self.stock = rejected.id, warehouse.lot_stock_id.id
            point = env["pan.quality.point"].create(
                {
                    "title": self.name,
                    "picking_type_ids": [(6, 0, warehouse.in_type_id.ids)],
                    "product_ids": [(6, 0, product.ids)],
                    "company_id": warehouse.company_id.id,
                    "failure_location_ids": [(6, 0, rejected.ids)],
                }
            )
            supplier = env.ref("stock.stock_location_suppliers")
            picking = env["stock.picking"].create(
                {
                    "picking_type_id": warehouse.in_type_id.id,
                    "location_id": supplier.id,
                    "location_dest_id": warehouse.lot_stock_id.id,
                    "move_ids": [
                        (
                            0,
                            0,
                            {
                                "product_id": product.id,
                                "product_uom_qty": 10,
                                "location_id": supplier.id,
                                "location_dest_id": warehouse.lot_stock_id.id,
                            },
                        )
                    ],
                }
            )
            picking.action_confirm()
            self.ids = picking.id, picking.pan_check_ids.id, point.id, product.id

    def clean(self):
        with self.transaction() as env:
            picking, _check, point, product = self.ids
            env.cr.execute("DELETE FROM pan_quality_check WHERE point_id = %s", [point])
            env.cr.execute("DELETE FROM pan_quality_point WHERE id = %s", [point])
            env.cr.execute(
                "DELETE FROM stock_move_line WHERE product_id = %s", [product]
            )
            env.cr.execute("DELETE FROM stock_move WHERE product_id = %s", [product])
            env.cr.execute("DELETE FROM stock_quant WHERE product_id = %s", [product])
            env.cr.execute("DELETE FROM stock_picking WHERE id = %s", [picking])
            env["stock.location"].browse(self.rejected).active = False
            env["product.product"].browse(product).active = False

    @mute_logger("odoo.sql_db", "odoo.service.model")
    def test_two_answers(self):
        """One wins, the other hears it was answered already; never the last one over the first."""
        _picking, check, _point, _product = self.ids
        results = self.together(
            lambda env: env["pan.quality.check"].browse(check).action_pass(),
            lambda env: env["pan.quality.check"].browse(check).action_fail(),
        )
        refused = [r for r in results if isinstance(r, UserError)]
        self.assertEqual(len(refused), 1, results)
        self.assertIn("answered already", str(refused[0]))

    @mute_logger("odoo.sql_db", "odoo.service.model")
    def test_fail_while_it_is_validated(self):
        """Passed, then checked again and failed at the moment somebody else books: not both."""
        picking, check, _point, _product = self.ids
        with self.transaction() as env:
            env["pan.quality.check"].browse(check).action_pass()

        def again(env):
            return (
                env["pan.quality.check"]
                .browse(check)
                .action_check_again()
                ._answer("fail")
            )

        def validate(env):
            return env["stock.picking"].browse(picking).button_validate()

        self.together(again, validate)
        with self.transaction() as env:
            record = env["stock.picking"].browse(picking)
            last = record.pan_check_ids.filtered(lambda c: not c.replaced_by_id)
            self.assertNotEqual(
                (record.state, last.state), ("done", "fail"), "booked over a failure"
            )

    @mute_logger("odoo.sql_db", "odoo.service.model")
    def test_two_amounts_while_it_is_validated(self):
        """Two say how many failed and a third validates: one of the amounts goes, and ten came in."""
        picking, check, _point, product = self.ids
        with self.transaction() as env:
            env["pan.quality.check"].browse(check).action_fail()

        def move(quantity):
            def call(env):
                location = env["stock.location"].browse(self.rejected)
                record = env["pan.quality.check"].browse(check)
                record._set_failure_location(location, quantity)

            return call

        def validate(env):
            return env["stock.picking"].browse(picking).button_validate()

        self.together(move(2), move(3), validate)
        with self.transaction() as env:
            record = env["stock.picking"].browse(picking)
            if record.state != "done":  # validated before anybody said where to
                record.button_validate()
            env.flush_all()
            env.cr.execute(
                "SELECT location_id, SUM(quantity) FROM stock_quant WHERE product_id = %s"
                " AND location_id IN %s GROUP BY location_id",
                [product, (self.stock, self.rejected)],
            )
            count = dict(env.cr.fetchall())
            failed = env["pan.quality.check"].browse(check).failed_qty
            self.assertIn(failed, (2, 3))
            self.assertEqual(count, {self.rejected: failed, self.stock: 10 - failed})
