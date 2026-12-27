# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import itertools

from odoo.exceptions import UserError
from odoo.tests import tagged

from .test_quality_failure import FailureCommon


class AlongCommon(FailureCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.customer = cls.env.ref("stock.stock_location_customers")
        cls.out = cls.warehouse.out_type_id

    def _goods(self, tracking="lot"):
        """Ten in stock; with lots, five of A and five of B."""
        product = self.env["product.product"].create(
            {"name": "Goods", "is_storable": True, "tracking": tracking}
        )
        for name in "AB" if tracking == "lot" else ("",):
            lot = name and self.env["stock.lot"].create(
                {"name": name, "product_id": product.id}
            )
            self.env["stock.quant"]._update_available_quantity(
                product, self.stock, 5 if name else 10, lot_id=lot or None
            )
        return product

    def _delivery(self, *products, kind=None, dest=None):
        lines = [(product, 10) for product in products]
        return self._transfer(
            kind or self.out, self.stock, dest or self.customer, lines
        )

    def _by_hand(self, picking, product, lot=False, **vals):
        values = {"title": "Look", "must_pass": True, **vals}
        return picking._pan_make_check(values, product, lot)

    def _lines_of(self, picking, product, lot=False):
        return picking.move_line_ids.filtered(
            lambda x: x.product_id == product and lot in (False, x.lot_id.name)
        )

    def _validate(self, picking):
        return picking.with_context(skip_backorder=True).button_validate()

    def _rest(self, picking, good=0):
        """Process the rest, in the dialog of the failed checks."""
        action = self._validate(picking)
        self.assertEqual(action["res_model"], "pan.quality.failed.wizard")
        wizard = self.env[action["res_model"]].browse(action["res_id"])
        wizard = wizard.with_user(self.worker)
        wizard.line_ids.good_qty = good
        wizard.action_rest()
        self.assertEqual(picking.state, "done")

    def _gone(self, product, lot=False):
        """What left for the customer, read from the lines."""
        lines = (
            self.env["stock.move.line"]
            .search(
                [
                    ("product_id", "=", product.id),
                    ("location_dest_id", "=", self.customer.id),
                    ("state", "=", "done"),
                ]
            )
            .filtered(lambda x: lot in (False, x.lot_id.name))
        )
        return sum(lines.mapped("quantity_product_uom"))


@tagged("post_install", "-at_install")
class TestAlong(AlongCommon):
    """What failed, or what nobody looked at yet, never leaves without a check."""

    def _asked(self, frequency, measure_on, picking_type, product, lot):
        """A transfer with one check, that no plan makes again after this."""
        point = self.env["pan.quality.point"]
        if frequency != "by_hand":
            point = self._point(
                frequency=frequency,
                frequency_percentage=100,
                frequency_nth=1,
                measure_on=measure_on,
                picking_type_ids=[(6, 0, picking_type.ids)],
                product_ids=[(6, 0, product.ids)],
            )
        picking = self._delivery(product, self.rest, kind=picking_type)
        picking.sudo()._pan_sync_checks()
        if frequency == "by_hand":
            self._by_hand(picking, self.of, lot)
        elif frequency == "on_demand":
            picking._pan_make_check({"point_id": point.id}, self.of, lot)
        # The next one is not drawn, or counted.
        point.write({"frequency_percentage": 0.001, "frequency_nth": 100000})
        checks = picking.pan_check_ids
        if lot:
            mine = checks.filtered(lambda c: c.lot_name == lot)
            (checks - mine).action_pass()
            checks = mine
        self.assertEqual(len(checks), 1)
        return picking, checks

    def _part(self, route, picking, product, lot, state):
        """Process, or put on another transfer, a part of it. Gives the other transfer."""
        before = self.env["stock.picking"].search([])
        mine = self._lines_of(picking, product, lot)
        if route == "rest" and state == "fail":
            self._rest(picking)
        elif route == "rest":
            (picking.move_line_ids - mine).picked = True
            self.assertIs(self._validate(picking), True)
        elif route == "good":
            self._rest(picking, good=2)
        elif route == "split":
            mine.quantity = 3
            picking.action_split_transfer()
        elif route == "wave":
            mine._add_to_wave()
        return self.env["stock.picking"].search([]) - before

    def _refused(self, picking):
        """Not with the button, and not in another way."""
        picking.sudo().action_assign()
        self.assertIsInstance(self._validate(picking), dict)
        with self.assertRaises(UserError), self.env.cr.savepoint():
            picking.move_ids.picked = True
            picking._action_done()
        self.assertNotEqual(picking.state, "done")

    def test_never_without_a_check(self):
        """Every kind of check, about every kind of thing, not answered or failed, on every way to go on in parts."""
        self.rest = self.other
        self.env["stock.quant"]._update_available_quantity(
            self.rest, self.stock, 100000
        )
        routes = ["rest", "good", "split"]
        if "batch_id" in self.env["stock.picking"]._fields:
            routes.append("wave")
        ways = itertools.product(
            ("all", "random", "nth", "periodical", "on_demand", "by_hand"),
            ("operation", "product", "line", "lot"),
            ("none", "fail"),
            routes,
            (self.out, self.warehouse.int_type_id),
        )
        for frequency, about, state, route, kind in ways:
            if route == "good" and state == "none":
                continue  # nothing is known to be good
            if about == "operation" and route in ("rest", "good"):
                continue  # it holds all of it back
            with self.subTest(
                frequency=frequency, about=about, state=state, route=route, kind=kind
            ):
                lot = "B" if about == "lot" else False
                product = self._goods("lot" if lot else "none")
                measure_on = "line" if lot else about
                self.of = (
                    self.env["product.product"] if about == "operation" else product
                )
                picking, check = self._asked(frequency, measure_on, kind, product, lot)
                if state == "fail":
                    check.action_fail()
                other = self._part(route, picking, product, lot, state)
                self.assertEqual(len(other), 1)
                todo = other.pan_check_ids.filtered(lambda c: c.state == "none")
                mine = todo.filtered(lambda c: c.lot_name == lot)
                self.assertEqual((len(mine), mine.product_id), (1, self.of))
                self._refused(other)
                if route == "split":
                    self._refused(picking)
                good = 2 if route == "good" else 0
                self.assertEqual(self._gone(product, lot), good)
                other.pan_check_ids.filtered(lambda c: c.state == "none").with_user(
                    self.worker
                ).action_pass()
                self.assertIs(self._validate(other), True)

    def test_failed_by_hand(self):
        """The rest goes; what failed is on the backorder with a new check, and that one again."""
        product, other = self._goods("none"), self._goods("none")
        picking = self._delivery(product, other)
        check = self._by_hand(
            picking, product, note="<p>How</p>", reason="<p>Asked by phone</p>"
        )
        check.action_fail()
        self._rest(picking)
        self.assertEqual((self._gone(product), self._gone(other)), (0, 10))
        self.assertEqual((check.picking_id, check.state), (picking, "fail"))
        again = picking.backorder_ids.pan_check_ids
        self.assertRecordValues(
            again,
            [
                {
                    "origin_id": check.id,
                    "state": "none",
                    "is_manual": True,
                    "product_id": product.id,
                    "title": "Look",
                }
            ],
        )
        self.assertIn("How", again.note)
        self.assertIn("Asked by phone", again.reason)

    def test_accepted(self):
        """What a manager let through is not asked again; nor is what passed, or did not have to pass."""
        for must_pass, answer in ((True, "accept"), (True, "pass"), (False, "fail")):
            product, other = self._goods("none"), self._goods("none")
            picking = self._delivery(product, other)
            check = self._by_hand(picking, product, must_pass=must_pass)
            if answer == "pass":
                check.action_pass()
            else:
                check.action_fail()
            if answer == "accept":
                check.with_user(self.manager).sudo(False)._accept("Good enough")
            self._lines_of(picking, other).picked = True
            self._validate(picking)
            self.assertEqual(picking.state, "done")
            self.assertFalse(picking.backorder_ids.pan_check_ids)

    def test_failure_location_not_picked(self):
        """What would go to the failure location stays behind: it does not go on as if nothing was wrong."""
        product, other = self._goods("none"), self._goods("none")
        self._point(
            frequency="periodical",
            picking_type_ids=[(6, 0, self.out.ids)],
            product_ids=[(6, 0, product.ids)],
            failure_location_ids=[(6, 0, self.rejected.ids)],
        )
        picking = self._delivery(product, other)
        self._fail(picking.pan_check_ids)
        self._lines_of(picking, other).picked = True
        self._validate(picking)
        self._refused(picking.backorder_ids)

    def test_two_checks(self):
        """Each of them goes along, also when they are called the same, and nothing is asked twice."""
        product, other = self._goods("none"), self._goods("none")
        picking = self._delivery(product, other)
        first, second = (self._by_hand(picking, product) for _one in range(2))
        first.action_fail()
        second.action_fail()
        self._rest(picking)
        checks = picking.backorder_ids.pan_check_ids
        self.assertEqual(checks.origin_id, first | second)
        picking.backorder_ids._pan_sync_checks()
        self.assertEqual(len(picking.backorder_ids.pan_check_ids), 2)

    def test_not_on_a_done_transfer(self):
        """More of what failed, or its lot, cannot be added afterwards."""
        product, other = self._goods("none"), self._goods("none")
        picking = self._delivery(product, other)
        self._by_hand(picking, product).action_fail()
        self._rest(picking, good=2)
        line = self._lines_of(picking, product)
        line.quantity = 1
        line.quantity = 2
        with self.assertRaisesRegex(UserError, "failed quality checks"):
            line.quantity = 3
        with self.assertRaisesRegex(UserError, "failed quality checks"):
            line.copy({"move_id": line.move_id.id, "quantity": 1})

    def test_lot_by_hand(self):
        """A check on lot B is about lot B only: A goes, the dialog does not open again."""
        for state in ("none", "fail"):
            product = self._goods()
            picking = self._delivery(product)
            check = self._by_hand(picking, product, "B")
            if state == "fail":
                check.action_fail()
                self._rest(picking)
            else:
                self._lines_of(picking, product, "A").picked = True
                self.assertIs(self._validate(picking), True)
            self.assertEqual(self._gone(product), 5)
            backorder = picking.backorder_ids
            self.assertEqual(backorder.pan_check_ids.lot_name, "B")
            self._refused(backorder)

    def test_rest_of_dozens(self):
        """Five pieces are good: five go, and not 0.42 of a dozen for ever."""
        product = self._goods("none")
        self.env["stock.quant"]._update_available_quantity(product, self.stock, 14)
        dozen = self.env.ref("uom.product_uom_dozen")
        picking = self._transfer(self.out, self.stock, self.customer, [(product, 24)])
        picking.sudo().do_unreserve()
        picking.sudo().move_ids.write({"product_uom": dozen.id, "product_uom_qty": 2})
        picking.sudo().action_assign()
        picking.sudo().move_line_ids.write({"product_uom_id": dozen.id, "quantity": 2})
        self._by_hand(picking, product).action_fail()
        self._rest(picking, good=5)
        self.assertEqual(self._gone(product), 5)
        rest = picking.backorder_ids.move_ids
        self.assertEqual(
            (rest.product_qty, sum(picking.move_ids.mapped("product_qty"))), (19, 5)
        )
        self._refused(picking.backorder_ids)

    def test_line_is_gone(self):
        """A check by hand on a line that is reserved again: it is about the goods on the new line."""
        product = self._goods("none")
        point = self._point(
            frequency="on_demand",
            measure_on="line",
            picking_type_ids=[(6, 0, self.out.ids)],
            product_ids=[(6, 0, product.ids)],
        )
        picking = self._delivery(product)
        picking._pan_make_check({"point_id": point.id}, product)
        picking.sudo().do_unreserve()
        self._refused(picking)
