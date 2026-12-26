# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from datetime import timedelta

from psycopg2 import IntegrityError

from odoo import fields
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import tagged
from odoo.tools import mute_logger

from .common import QualityCommon


@tagged("post_install", "-at_install")
class TestPoint(QualityCommon):
    def test_products_and_categories(self):
        parent = self.env["product.category"].create({"name": "Metal"})
        child = self.env["product.category"].create(
            {"name": "Bolts", "parent_id": parent.id}
        )
        self.other.categ_id = child
        point = self._point(
            product_ids=False, product_category_ids=[(6, 0, parent.ids)]
        )
        self.assertTrue(point._is_for(self.other))
        self.assertFalse(point._is_for(self.product))
        point.product_ids = self.product
        self.assertTrue(point._is_for(self.product))
        point.write({"product_ids": False, "product_category_ids": False})
        self.assertTrue(point._is_for(self.serial))

    def test_per_operation_product_line(self):
        self._point(title="Truck", measure_on="operation", product_ids=False)
        self._point(title="Each", measure_on="product", product_ids=False)
        self._point(title="Lot", measure_on="line", product_ids=self.serial.ids)
        picking = self._receipt([(self.product, 5), (self.serial, 6)])
        titles = sorted(picking.pan_check_ids.mapped("title"))
        self.assertEqual(titles, ["Each", "Each", "Lot", "Truck"])
        line = picking.move_line_ids.filtered(lambda x: x.product_id == self.serial)
        line.write({"lot_name": "A", "quantity": 3})
        line.copy({"lot_name": "B", "quantity": 3, "picking_id": picking.id})
        picking._pan_sync_checks()
        lots = picking.pan_check_ids.filtered(lambda c: c.title == "Lot")
        self.assertEqual(sorted(lots.mapped("lot_name")), ["A", "B"])

    def test_other_operation_and_archived(self):
        self._point(picking_type_ids=[(6, 0, self.warehouse.out_type_id.ids)])
        self._point(active=False)
        self._point(frequency="on_demand")
        self.assertFalse(self._receipt().pan_check_ids)

    def test_random_is_the_same_again(self):
        point = self._point(frequency="random", frequency_percentage=50)
        pickings = [self._receipt() for _i in range(40)]
        first = [bool(p.pan_check_ids) for p in pickings]
        self.assertTrue(8 < sum(first) < 32, sum(first))
        for picking in pickings:
            picking._pan_sync_checks()
        self.assertEqual([bool(p.pan_check_ids) for p in pickings], first)
        self.assertEqual(point.check_count, sum(first))

    def test_periodical(self):
        self._point(frequency="periodical", frequency_count=1, frequency_unit="week")
        first = self._receipt()
        self.assertEqual(len(first.pan_check_ids), 1)
        self.assertFalse(self._receipt().pan_check_ids)
        first._pan_sync_checks()
        self.assertEqual(len(first.pan_check_ids), 1, "its own check stays")
        self.env.cr.execute(
            "UPDATE pan_quality_check SET create_date = %s WHERE id = %s",
            [fields.Datetime.now() - timedelta(days=8), first.pan_check_ids.id],
        )
        first.pan_check_ids.invalidate_recordset()
        self.assertEqual(len(self._receipt().pan_check_ids), 1)

    def test_every_nth(self):
        """Every 10th bolt, over the receipts: 6, 6 and 20 have number 10, and 20 and 30."""
        point = self._point(frequency="nth", frequency_nth=10)
        receipts = [self._receipt([(self.product, n)]) for n in (6, 6, 20, 1)]
        found = [len(r.pan_check_ids) for r in receipts]
        self.assertEqual(found, [0, 1, 1, 0])
        self.assertEqual(receipts[2].pan_check_ids.sample, "2 of 20 Units")
        box = self.env.ref("uom.product_uom_dozen")
        point.write({"frequency_nth": 2, "frequency_uom_id": box.id})
        self.assertFalse(self._receipt([(self.product, 12)]).pan_check_ids, "45")
        self.assertTrue(self._receipt([(self.product, 3)]).pan_check_ids, "48 is 4")

    def test_changed_point_reaches_open_checks_only(self):
        point = self._point(test_type="measure", tolerance_min=9, tolerance_max=11)
        done, todo = self._receipt(), self._receipt()
        done.pan_check_ids._answer(measure=10)
        point.tolerance_max = 9.5
        self.assertEqual(todo.pan_check_ids.tolerance_max, 9.5)
        self.assertEqual(done.pan_check_ids.tolerance_max, 11)
        self.assertEqual(done.pan_check_ids.state, "pass")

    def test_limits(self):
        with self.assertRaises(ValidationError):
            self._point(test_type="measure", tolerance_min=2, tolerance_max=1)
        with self.assertRaises(IntegrityError), mute_logger("odoo.sql_db"):
            self._point(frequency="random", frequency_percentage=0)

    def test_only_the_manager_changes_points(self):
        point = self._point()
        for user in (self.worker, self.quality_user):
            with self.assertRaises(AccessError):
                point.with_user(user).title = "x"
        point.with_user(self.manager).title = "x"
        self.assertEqual(point.name[:3], "QCP")
