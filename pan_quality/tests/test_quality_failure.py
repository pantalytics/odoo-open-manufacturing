# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import QualityCommon


class FailureCommon(QualityCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.view = cls.warehouse.view_location_id
        cls.rejected = cls._location("Rejected")
        cls.repair = cls._location("Repair")
        cls.warehouse.int_type_id.active = True
        cls.unit = cls.env["product.product"].create(
            {"name": "Motor", "is_storable": True, "tracking": "serial"}
        )

    @classmethod
    def _location(cls, name, parent=None):
        return cls.env["stock.location"].create(
            {
                "name": name,
                "location_id": (parent or cls.view).id,
                "usage": "internal",
            }
        )

    @classmethod
    def _failing(cls, *products, **vals):
        return cls._point(
            **{
                "product_ids": [(6, 0, [p.id for p in products or (cls.product,)])],
                "failure_location_ids": [(6, 0, (cls.rejected | cls.repair).ids)],
                **vals,
            }
        )

    def _count(self, product, key=("location_id",)):
        """What is on hand by location, read from the table: not with a method that the booking uses as well."""
        self.env.flush_all()
        columns = ", ".join(f"q.{name}" for name in key)
        self.env.cr.execute(
            f"SELECT {columns}, SUM(quantity), SUM(reserved_quantity) FROM stock_quant q "
            f"JOIN stock_location l ON l.id = q.location_id AND l.usage = 'internal' "
            f"WHERE q.product_id = %s GROUP BY {columns}",
            [product.id],
        )
        return {row[:-2]: row[-2:] for row in self.env.cr.fetchall()}

    def _stock(self, product, reserved=0, **expected):
        """expected: {name of the location: quantity}. Everything else has to be empty."""
        found = {}
        names = self.env["stock.location"]
        for (location,), (quantity, _held) in self._count(product).items():
            if quantity:
                found[names.browse(location).name] = quantity
        self.assertEqual(found, expected)
        self.assertEqual(
            sum(held for _quantity, held in self._count(product).values()), reserved
        )

    def _lots(self, product):
        """{(location, lot): quantity}"""
        found = self._count(product, ("location_id", "lot_id"))
        location, lot = self.env["stock.location"], self.env["stock.lot"]
        return {
            (location.browse(place).name, lot.browse(name).name): quantity
            for (place, name), (quantity, _held) in found.items()
            if quantity
        }

    def _fail(self, check, quantity=0, lots=None, location=None):
        check.action_fail()
        check._set_failure_location(location or self.rejected, quantity, lots)

    def _transfer(self, kind, source, dest, lines, confirm=True):
        picking = self.env["stock.picking"].create(
            {
                "picking_type_id": kind.id,
                "location_id": source.id,
                "location_dest_id": dest.id,
                "move_ids": [
                    (
                        0,
                        0,
                        {
                            "product_id": product.id,
                            "product_uom_qty": quantity,
                            "location_id": source.id,
                            "location_dest_id": dest.id,
                        },
                    )
                    for product, quantity in lines
                ],
            }
        )
        if confirm:
            picking.action_confirm()
            picking.action_assign()
        return picking.with_user(self.worker)


@tagged("post_install", "-at_install")
class TestFailure(FailureCommon):
    def test_two_of_ten(self):
        """In the dialog, in one validation."""
        self._failing()
        picking = self._receipt([(self.product, 10), (self.other, 5)])
        wizard = self._wizard(picking.button_validate())
        wizard.action_fail()
        self.assertEqual((wizard.failed_qty, wizard.failed_unit), (10, "Units"))
        wizard.write({"failure_location_id": self.rejected.id, "failed_qty": 2})
        wizard.action_next()
        self.assertEqual(picking.pan_check_ids.failed_text, "2 Units")
        lines = picking.move_line_ids.filtered(lambda x: x.product_id == self.product)
        self.assertEqual(
            {line.location_dest_id: line.quantity for line in lines},
            {self.stock: 8, self.rejected: 2},
        )
        picking.button_validate()
        self.assertEqual(picking.state, "done")
        self.assertFalse(picking.backorder_ids, "all ten came in")
        self._stock(self.product, Stock=8, Rejected=2)
        self._stock(self.other, Stock=5)
        moves = picking.move_ids.filtered(lambda m: m.product_id == self.product)
        self.assertEqual(sum(moves.mapped("quantity")), 10)
        self.assertEqual(sum(moves.mapped("product_uom_qty")), 10)

    def test_all_is_the_default(self):
        self._failing()
        picking = self._receipt()
        wizard = self._wizard(picking.button_validate())
        wizard.action_fail()
        wizard.failure_location_id = self.rejected
        wizard.failed_qty = 0
        with self.assertRaisesRegex(UserError, "enter the quantity"):
            wizard.action_next()
        wizard.failed_qty = 10
        wizard.action_next()
        self.assertFalse(picking.pan_check_ids.failed_qty)
        picking.button_validate()
        self._stock(self.product, Rejected=10)
        self.assertEqual(picking.move_ids.location_dest_id, self.rejected)

    def test_what_is_refused(self):
        self._failing()
        check = self._receipt().pan_check_ids
        check.action_fail()
        for quantity in (-1, 11, float("nan"), float("inf"), True, "2", 0.001):
            with self.assertRaises(UserError):
                check._set_failure_location(self.rejected, quantity)
        with self.assertRaises(UserError):
            check._set_failure_location(self.rejected, lots={"X": 1})
        with self.assertRaises(UserError):
            check._set_failure_location(self.rejected, lots=["X"])
        with self.assertRaisesRegex(UserError, "not a failure location"):
            check._set_failure_location(self.stock, 2)
        for vals in ({"failed_qty": 1}, {"failed_lots": {"X": 1}}):
            with self.assertRaisesRegex(UserError, "only answered"):
                check.with_user(self.manager).write(vals)
        self.assertFalse(check.failure_location_id)

    def test_changed_before_it_is_done(self):
        """More comes in, another location or amount, checked again: what goes where is worked out each time."""
        self._failing()
        picking = self._receipt()
        check = picking.pan_check_ids
        self._fail(check, 2)
        check._set_failure_location(self.repair, 3)
        picking.move_line_ids.filtered(
            lambda x: x.location_dest_id == self.repair
        ).location_dest_id = self.stock  # changed back on the transfer
        self.env["stock.move.line"].with_user(self.worker).create(
            {
                "move_id": picking.move_ids.id,
                "picking_id": picking.id,
                "product_id": self.product.id,
                "quantity": 4,
                "location_id": self.supplier.id,
                "location_dest_id": self.stock.id,
            }
        )
        again = check.action_check_again()
        self.assertEqual(picking.move_line_ids.location_dest_id, self.stock)
        self._fail(again, 5)
        picking.button_validate()
        self.assertEqual(picking.state, "done")
        self._stock(self.product, Stock=9, Rejected=5)

    def test_checked_again_and_passed(self):
        self._failing()
        picking = self._receipt()
        self._fail(picking.pan_check_ids)
        picking.pan_check_ids.action_check_again().action_pass()
        picking.button_validate()
        self._stock(self.product, Stock=10)

    def test_two_checks(self):
        """Each says what it found: together never more than there is."""
        self._failing(title="Colour")
        self._failing(title="Size")
        colour, size = self._receipt().pan_check_ids.sorted("title")
        picking = colour.picking_id
        self._fail(colour, 2)
        self._fail(size, 9, location=self.repair)
        picking.button_validate()
        self._stock(self.product, Rejected=2, Repair=8)

    def test_a_part_comes_in(self):
        """Six of ten, two of them failed: four are still to come."""
        self._failing()
        picking = self._receipt()
        self._fail(picking.pan_check_ids, 2)
        good = picking.move_line_ids.filtered(
            lambda x: x.location_dest_id == self.stock
        )
        good.quantity = 4
        picking.with_context(skip_backorder=True).button_validate()
        self.assertEqual(picking.state, "done")
        self._stock(self.product, Stock=4, Rejected=2)
        backorder = picking.backorder_ids
        self.assertEqual(sum(backorder.move_ids.mapped("product_uom_qty")), 4)
        self.assertEqual(backorder.move_line_ids.location_dest_id, self.stock)
        self.assertEqual(backorder.pan_check_ids.state, "none")
        backorder.pan_check_ids.action_pass()
        backorder.button_validate()
        self._stock(self.product, Stock=8, Rejected=2)

    def test_only_what_is_picked(self):
        """Of a transfer with a line that is not picked, the failed ones are taken from what goes."""
        self._failing()
        picking = self._receipt()
        line = picking.move_line_ids
        line.quantity = 6
        rest = line.copy({"move_id": line.move_id.id, "quantity": 4})
        self._fail(picking.pan_check_ids, 5)
        self.assertEqual(rest.location_dest_id, self.stock)
        rest.picked = False
        (picking.move_line_ids - rest).picked = True
        picking.with_context(skip_backorder=True).button_validate()
        self._stock(self.product, Stock=1, Rejected=5)
        backorder = picking.backorder_ids
        self.assertEqual(sum(backorder.move_ids.mapped("product_uom_qty")), 4)
        self.assertNotIn(self.rejected, backorder.move_line_ids.location_dest_id)

    def test_other_unit(self):
        """Two pieces of a dozen."""
        self._failing()
        picking = self._receipt([(self.product, 1)], confirm=False)
        picking.move_ids.product_uom = self.env.ref("uom.product_uom_dozen")
        picking.action_confirm()
        wizard = self._wizard(picking.button_validate())
        wizard.action_fail()
        self.assertEqual(wizard.failed_qty, 12)
        wizard.write({"failure_location_id": self.rejected.id, "failed_qty": 2})
        wizard.action_next()
        picking.button_validate()
        self.assertFalse(picking.backorder_ids)
        self._stock(self.product, Stock=10, Rejected=2)

    def test_lots(self):
        self._failing(self.serial)
        picking = self._receipt([(self.serial, 10)])
        check = picking.pan_check_ids
        check.action_fail()
        with self.assertRaisesRegex(UserError, "enter the lot"):
            check._set_failure_location(self.rejected, 2)
        line = picking.move_line_ids
        line.write({"quantity": 6, "lot_name": "A"})
        line.copy({"move_id": line.move_id.id, "quantity": 4, "lot_name": "B"})
        with self.assertRaisesRegex(UserError, "choose the lots"):
            check._set_failure_location(self.rejected, 2)
        with self.assertRaisesRegex(UserError, "no more than 4"):
            check._set_failure_location(self.rejected, lots={"B": 5})
        check._set_failure_location(self.rejected, lots={"A": 1, "B": 2})
        self.assertEqual(check.failed_text, "A: 1, B: 2")
        picking.button_validate()
        self.assertEqual(
            self._lots(self.serial),
            {
                ("Stock", "A"): 5,
                ("Rejected", "A"): 1,
                ("Stock", "B"): 2,
                ("Rejected", "B"): 2,
            },
        )

    def test_check_per_lot(self):
        self._failing(self.serial, measure_on="line")
        picking = self._receipt([(self.serial, 10)])
        line = picking.move_line_ids
        line.write({"quantity": 6, "lot_name": "A"})
        line.copy({"move_id": line.move_id.id, "quantity": 4, "lot_name": "B"})
        picking._pan_sync_checks()
        first, second = picking.pan_check_ids.sorted("lot_name")
        self._fail(first, 2)
        second.action_pass()
        picking._pan_sync_checks()
        self.assertEqual(len(picking.pan_check_ids), 2, "splitting asks nothing new")
        picking.button_validate()
        self.assertEqual(
            self._lots(self.serial),
            {("Stock", "A"): 4, ("Rejected", "A"): 2, ("Stock", "B"): 4},
        )

    def test_serial_numbers_in_the_dialog(self):
        self._failing(self.unit)
        picking = self._receipt([(self.unit, 3)])
        line = picking.move_line_ids[0]
        (picking.move_line_ids - line).unlink()
        line.write({"quantity": 1, "lot_name": "S1"})
        for name in ("S2", "S3"):
            line.copy({"move_id": line.move_id.id, "quantity": 1, "lot_name": name})
        wizard = self._wizard(picking.button_validate())
        wizard.action_fail()
        self.assertEqual(wizard.failed_line_ids.mapped("name"), ["S1", "S2", "S3"])
        wizard.failure_location_id = self.rejected
        wizard.failed_line_ids.failed_qty = 0
        with self.assertRaisesRegex(UserError, "enter the quantity"):
            wizard.action_next()
        wizard.failed_line_ids[1].failed_qty = 1
        wizard.action_next()
        self.assertEqual(picking.pan_check_ids.failed_text, "S2")
        picking.button_validate()
        self.assertEqual(
            self._lots(self.unit),
            {("Stock", "S1"): 1, ("Rejected", "S2"): 1, ("Stock", "S3"): 1},
        )

    def test_another_lot_after_the_answer(self):
        """The number that failed was typed wrong: nobody knows any more what failed."""
        self._failing(self.serial)
        picking = self._receipt([(self.serial, 5)])
        picking.move_line_ids.lot_name = "A"
        self._fail(picking.pan_check_ids, 2)
        picking.move_line_ids.lot_name = "B"
        with self.assertRaisesRegex(UserError, "Check again"):
            picking.button_validate()
        self.assertNotEqual(picking.state, "done")
        self._fail(picking.pan_check_ids.action_check_again(), 2)
        picking.button_validate()
        self.assertEqual(
            self._lots(self.serial), {("Stock", "B"): 3, ("Rejected", "B"): 2}
        )

    def test_package(self):
        self._failing()
        picking = self._receipt([(self.product, 10), (self.other, 5)])
        box = self.env["stock.package"].create({"name": "BOX-Q"})
        picking.move_line_ids.result_package_id = box
        self._fail(picking.pan_check_ids, 2)
        failed = picking.move_line_ids.filtered("pan_failed_check_id")
        self.assertFalse(failed.result_package_id)
        picking.pan_check_ids._set_failure_location(self.repair, 3)
        picking.button_validate()
        self.assertEqual(
            {
                key: quantity
                for key, (quantity, _held) in self._count(
                    self.product, ("location_id", "package_id")
                ).items()
            },
            {(self.stock.id, box.id): 7, (self.repair.id, None): 3},
        )
        self.assertEqual(box.location_id, self.stock)

    def test_reserved_package_and_lots(self):
        """An internal transfer of what is in stock: what was reserved is used, and nothing else."""
        kind, shelf = self.warehouse.int_type_id, self._location("Shelf")
        lots = self.env["stock.lot"].create(
            [{"name": n, "product_id": self.serial.id} for n in ("A", "B")]
        )
        box = self.env["stock.package"].create({"name": "BOX-R"})
        update = self.env["stock.quant"]._update_available_quantity
        update(self.serial, self.stock, 6, lot_id=lots[0], package_id=box)
        update(self.serial, self.stock, 20, lot_id=lots[1])
        self._failing(self.serial, picking_type_ids=[(6, 0, kind.ids)])
        picking = self._transfer(kind, self.stock, shelf, [(self.serial, 10)])
        self.assertEqual(sum(picking.move_line_ids.mapped("quantity")), 10)
        self._fail(picking.pan_check_ids, lots={"A": 2, "B": 1})
        self._stock(self.serial, reserved=10, Stock=26)
        picking.button_validate()
        self.assertEqual(picking.state, "done")
        self.assertFalse(picking.backorder_ids)
        self._stock(self.serial, Stock=16, Shelf=7, Rejected=3)
        self.assertEqual(
            self._lots(self.serial),
            {
                ("Shelf", "A"): 4,
                ("Rejected", "A"): 2,
                ("Shelf", "B"): 3,
                ("Rejected", "B"): 1,
                ("Stock", "B"): 16,
            },
        )

    def test_delivery_still_owes(self):
        """Eight go to the customer. The two that failed are not delivered, and are on the backorder."""
        kind = self.warehouse.out_type_id
        customer = self.env.ref("stock.stock_location_customers")
        self.env["stock.quant"]._update_available_quantity(self.product, self.stock, 11)
        self._failing(picking_type_ids=[(6, 0, kind.ids)])
        picking = self._transfer(kind, self.stock, customer, [(self.product, 10)])
        self._fail(picking.pan_check_ids, 2)
        picking.button_validate()
        self.assertEqual(picking.state, "done")
        delivered = picking.move_ids.filtered(lambda m: m.location_dest_id == customer)
        self.assertEqual(delivered.quantity, 8)
        backorder = picking.backorder_ids
        self.assertEqual(backorder.move_ids.product_uom_qty, 2)
        self.assertEqual(backorder.move_ids.location_dest_id, customer)
        self._stock(
            self.product,
            reserved=sum(backorder.move_ids.mapped("quantity")),
            Stock=1,
            Rejected=2,
        )
        self.assertEqual(backorder.move_ids.quantity, 1)
        # Now nothing of it is good.
        self._fail(backorder.pan_check_ids)
        backorder.with_context(skip_backorder=True).button_validate()
        self._stock(self.product, Rejected=3)
        self.assertEqual(backorder.backorder_ids.move_ids.product_uom_qty, 2)

    def test_next_transfer_gets_the_good_ones(self):
        """Two steps: what failed is not reserved for the next, also from a location below it."""
        self.warehouse.reception_steps = "two_steps"
        below = self._location("Below", self.warehouse.wh_input_stock_loc_id)
        self._failing(failure_location_ids=[(6, 0, below.ids)])
        entry = self.warehouse.wh_input_stock_loc_id
        picking = self._transfer(
            self.receipts, self.supplier, entry, [(self.product, 10)]
        )
        self._fail(picking.pan_check_ids, 2, location=below)
        picking.button_validate()
        self.assertEqual(picking.state, "done")
        following = picking.move_ids.move_dest_ids
        self.assertEqual(following.product_uom_qty, 8)
        self.assertEqual(following.move_line_ids.location_id, entry)
        self._stock(self.product, reserved=8, Input=8, Below=2)

    def test_pulled_transfer(self):
        """A pick for a delivery that waits for it: two are picked again."""
        shelf, out = self._location("Shelf"), self._location("Out")
        kind = self.warehouse.int_type_id
        customer = self.env.ref("stock.stock_location_customers")
        self.env["stock.quant"]._update_available_quantity(self.product, shelf, 12)
        self._failing(picking_type_ids=[(6, 0, kind.ids)])
        pick = self._transfer(kind, shelf, out, [(self.product, 10)], confirm=False)
        ship = self._transfer(
            self.warehouse.out_type_id, out, customer, [(self.product, 10)], False
        ).sudo()
        ship.move_ids.write(
            {
                "procure_method": "make_to_order",
                "move_orig_ids": [(6, 0, pick.move_ids.ids)],
            }
        )
        (pick.sudo() | ship).action_confirm()
        pick.sudo().action_assign()
        self._fail(pick.pan_check_ids, 2)
        pick.button_validate()
        self.assertEqual(ship.move_ids.quantity, 8)
        self.assertEqual(ship.move_ids.move_line_ids.location_id, out)
        backorder = pick.backorder_ids
        self.assertEqual(backorder.move_ids.product_uom_qty, 2)
        backorder.pan_check_ids.action_pass()
        backorder.button_validate()
        self.assertEqual(ship.move_ids.quantity, 10)
        ship.button_validate()
        self._stock(self.product, Rejected=2)

    def test_two_transfers_at_once(self):
        """As a batch does: each has its own failed ones."""
        self._failing()
        one, two = self._receipt(), self._receipt([(self.product, 7)])
        self._fail(one.pan_check_ids, 2)
        self._fail(two.pan_check_ids, 3, location=self.repair)
        (one | two).button_validate()
        self.assertEqual((one.state, two.state), ("done", "done"))
        self._stock(self.product, Stock=12, Rejected=2, Repair=3)

    def test_sold_and_bought(self):
        """Eight are delivered on the sales order, ten are received on the purchase order. Only with those apps."""
        partner = self.env["res.partner"].create({"name": "Partner"})
        line = {"product_id": self.product.id, "price_unit": 1}
        if "purchase_line_id" in self.env["stock.move"]._fields:
            point = self._failing()
            order = self.env["purchase.order"].create(
                {
                    "partner_id": partner.id,
                    "order_line": [(0, 0, {**line, "product_qty": 10})],
                }
            )
            order.button_confirm()
            picking = order.picking_ids
            self._fail(picking.pan_check_ids, 2)
            picking.button_validate()
            self.assertEqual(order.order_line.qty_received, 10)
            self.assertEqual(len(order.picking_ids), 1)
            self._stock(self.product, Stock=8, Rejected=2)
            point.active = False
        if "sale_line_id" in self.env["stock.move"]._fields:
            self.env["stock.quant"]._update_available_quantity(
                self.other, self.stock, 20
            )
            kind = self.warehouse.out_type_id
            self._failing(self.other, picking_type_ids=[(6, 0, kind.ids)])
            line = {"product_id": self.other.id, "price_unit": 1}
            order = self.env["sale.order"].create(
                {
                    "partner_id": partner.id,
                    "order_line": [(0, 0, {**line, "product_uom_qty": 10})],
                }
            )
            order.action_confirm()
            picking = order.picking_ids
            self._fail(picking.pan_check_ids, 2)
            picking.button_validate()
            self.assertEqual(order.order_line.qty_delivered, 8)
            backorder = order.picking_ids - picking
            backorder.pan_check_ids.action_pass()
            backorder.button_validate()
            self.assertEqual(order.order_line.qty_delivered, 10)
            self._stock(self.other, Stock=8, Rejected=2)

    def test_batch(self):
        """Only with stock_picking_batch: the run `all` of tools/ci_test.sh has it."""
        if "stock.picking.batch" not in self.env:
            return
        self._failing()
        one, two = self._receipt(), self._receipt([(self.product, 7)])
        batch = self.env["stock.picking.batch"].create(
            {
                "picking_type_id": self.receipts.id,
                "picking_ids": [(6, 0, (one | two).ids)],
            }
        )
        batch.action_confirm()
        self._fail(one.pan_check_ids, 2)
        two.pan_check_ids.action_pass()
        batch.action_done()
        self.assertEqual((one.state, two.state), ("done", "done"))
        self._stock(self.product, Stock=15, Rejected=2)

    def test_more_than_one_product(self):
        self._failing(self.product, self.other, measure_on="operation")
        picking = self._receipt([(self.product, 10), (self.other, 5)])
        check = picking.pan_check_ids
        check.action_fail()
        with self.assertRaisesRegex(UserError, "only all of it"):
            check._set_failure_location(self.rejected, 2)
        check._set_failure_location(self.rejected)
        picking.button_validate()
        self._stock(self.product, Rejected=10)
        self._stock(self.other, Rejected=5)

    def test_uneven_quantities(self):
        """Whatever the numbers, nothing is lost and nothing is made."""
        kilo = self.env.ref("uom.product_uom_kgm")
        sand = self.env["product.product"].create(
            {"name": "Sand", "is_storable": True, "uom_id": kilo.id}
        )
        self._failing(sand)
        came = failed = 0
        for total, bad in ((10, 0.33), (3.3, 1.1), (0.07, 0.01), (7.77, 7.76)):
            picking = self._receipt([(sand, total)])
            self._fail(picking.pan_check_ids, bad)
            picking.button_validate()
            self.assertEqual(picking.state, "done")
            came, failed = came + total, failed + bad
        count = {k[0]: v[0] for k, v in self._count(sand).items()}
        self.assertAlmostEqual(count[self.rejected.id], failed, 6)
        self.assertAlmostEqual(count[self.stock.id], came - failed, 6)
