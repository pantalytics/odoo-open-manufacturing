# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import itertools

from odoo.addons.pan_quality.tests.test_quality_failure import FailureCommon
from odoo.exceptions import UserError
from odoo.tests import Form, tagged
from odoo.tools import file_open

from .common import QualityMrpCommon

FREQUENCIES = ("all", "random", "nth", "periodical", "on_demand", "by_hand")


@tagged("post_install", "-at_install")
class TestAlongMrp(FailureCommon, QualityMrpCommon):
    """The same as `TestAlong` of transfers, for orders that are split, merged or closed with a backorder."""

    def _asked(self, frequency, about, located=True):
        """An order of ten with one check, that no plan makes again after this. With `located` what fails can go to a
        failure location."""
        product = self.env["product.product"].create(
            {
                "name": "Made",
                "is_storable": True,
                "tracking": "lot" if about == "lot" else "none",
            }
        )
        bom = self._bom(product)
        if about != "step":
            bom.operation_ids.unlink()
        point = self.env["pan.quality.point"]
        if frequency != "by_hand":
            where = (
                {"operation_id": bom.operation_ids[0].id}
                if about == "step"
                else {"picking_type_ids": [(6, 0, self.make.ids)]}
            )
            point = point.create(
                {
                    "title": "Look",
                    "frequency": frequency,
                    "frequency_percentage": 100,
                    "frequency_nth": 1,
                    "measure_on": {"lot": "line", "step": "product"}.get(about, about),
                    "product_ids": [(6, 0, product.ids)],
                    "failure_location_ids": [
                        (6, 0, self.rejected.ids if located else [])
                    ],
                    **where,
                }
            )
        order = self._order(product, 10)
        if about == "lot":
            order.lot_producing_ids = self.env["stock.lot"].create(
                {"name": "A", "product_id": product.id}
            )
            order._pan_sync_checks()
        at = order.workorder_ids[0] if about == "step" else order
        of = product.browse() if about == "operation" else product
        lot = "A" if about == "lot" else False
        if frequency == "by_hand":
            at._pan_make_check({"title": "Look", "must_pass": True}, of, lot)
        elif frequency == "on_demand":
            at._pan_make_check({"point_id": point.id}, of, lot)
        # The next one is not drawn, or counted.
        point.write({"frequency_percentage": 0.001, "frequency_nth": 100000})
        self.assertEqual(len(order.pan_check_ids), 1)
        return order

    def _parts(self, route, order):
        """What is open after it."""
        if route == "split":
            action = order.action_split()
            split = Form.from_action(self.env(user=self.operator), action)
            split.max_batch_size = 5
            split.save().action_split()
            return order.production_group_id.production_ids
        if route == "merge":
            other = self._order(order.product_id, 10)
            action = (order | other).action_merge()
            self.assertEqual(set((order | other).mapped("state")), {"cancel"})
            self.assertNotIn("none", order.pan_check_ids.mapped("state"))
            return order.browse(action["res_id"])
        order.qty_producing = 5
        order._set_qty_producing()
        order.move_raw_ids.picked = True
        action = order.button_mark_done()
        self.assertEqual(action["res_model"], "mrp.production.backorder")
        self.env[action["res_model"]].with_context(**action["context"]).with_user(
            self.operator
        ).create({}).action_backorder()
        self.assertEqual(order.state, "done")
        return order.production_group_id.production_ids - order

    def _todo(self, order):
        """Its one check to do. It does not close without, with the button or in another way."""
        self.assertIsInstance(order.button_mark_done(), dict)
        with self.assertRaises(UserError), self.env.cr.savepoint():
            order.write({"state": "done"})
        self.assertNotEqual(order.state, "done")
        todo = order.pan_check_ids.filtered(lambda c: c.state == "none")
        self.assertEqual(len(todo), 1)
        return todo

    def _close(self, orders):
        for order in orders:
            order.button_mark_done()
            self.assertEqual(order.state, "done")

    def _made(self, product, made, failed):
        expected = {"Stock": made - failed, "Rejected": failed}
        self._stock(product, **{name: n for name, n in expected.items() if n})

    def test_never_without_a_check(self):
        """Every kind of check, not answered or failed, on every way to make an order in other parts."""
        ways = itertools.product(
            FREQUENCIES,
            ("operation", "product", "lot", "step"),
            ("none", "fail"),
            (True, False),
            ("split", "merge"),
        )
        for frequency, about, state, located, route in ways:
            if frequency == "by_hand" and located:
                continue  # it has no failure location
            with self.subTest(
                frequency=frequency,
                about=about,
                state=state,
                located=located,
                route=route,
            ):
                order = self._asked(frequency, about, located)
                check = order.pan_check_ids
                if state == "fail":
                    check.action_fail()
                parts = self._parts(route, order)
                self.assertEqual(len(parts), 2 if route == "split" else 1)
                for part in parts:
                    if part == order and state == "fail":
                        self.assertIsInstance(part.button_mark_done(), dict)
                        self.assertNotEqual(part.state, "done")
                        check.action_check_again()
                    self._todo(part).action_pass()
                self._close(parts)
                made = 10 if route == "split" else 20
                self._made(order.product_id, made, 0)

    def test_as_many_failed_as_was_said(self):
        """Three, eight or all ten of ten failed: that many are in the failure location, and all others in stock."""
        ways = itertools.product(
            FREQUENCIES[:-1],
            ("operation", "product", "lot", "step"),
            (3, 8, 10),
            ("split", "merge", "backorder"),
        )
        for frequency, about, failed, route in ways:
            with self.subTest(
                frequency=frequency, about=about, failed=failed, route=route
            ):
                order = self._asked(frequency, about)
                self._fail(order.pan_check_ids, failed)
                parts = self._parts(route, order)
                rest = parts - order
                here = 0 if route == "merge" else min(failed, 5)
                if route == "split":
                    self._close(order)
                if route == "backorder" and failed == 3 and frequency != "all":
                    # It makes others.
                    self.assertFalse(rest.pan_check_ids)
                else:
                    todo = self._todo(rest)
                    if about == "lot" and not rest.lot_producing_ids:
                        rest.lot_producing_ids = self.env["stock.lot"].create(
                            {"name": "B", "product_id": rest.product_id.id}
                        )
                    if failed > here:
                        self._fail(todo, failed - here)
                    else:
                        todo.action_pass()
                self._close(rest)
                made = 20 if route == "merge" else 10
                self._made(order.product_id, made, failed)

    def test_serial_numbers(self):
        """Of three, the second failed; the numbers of the parts are not known yet."""
        self._bom(self.unit).operation_ids.unlink()
        self._failing(
            self.unit,
            picking_type_ids=[(6, 0, self.make.ids)],
            measure_on="line",
            frequency="periodical",
        )
        order = self._order(self.unit, 3)
        names = [{"name": n, "product_id": self.unit.id} for n in ("S1", "S2", "S3")]
        order.lot_producing_ids = self.env["stock.lot"].create(names[:2])
        order._pan_sync_checks()
        first, second = order.pan_check_ids.sorted("lot_name")
        first.action_pass()
        self._fail(second)
        rest = order._split_productions({order: [2, 1]}) - order
        rest.lot_producing_ids = self.env["stock.lot"].create(names[2:])
        self._todo(rest).action_pass()
        order.qty_producing = 2
        order._set_qty_producing()
        self._close(order | rest)
        self.assertEqual(
            self._lots(self.unit),
            {("Stock", "S1"): 1, ("Rejected", "S2"): 1, ("Stock", "S3"): 1},
        )

    def test_merged_checks(self):
        """Each that was open or failed is there once; what passed or was accepted is not asked again."""
        self.manager.group_ids += self.env.ref("mrp.group_mrp_user")
        order = self._asked("by_hand", "product")
        product = order.product_id
        other = self._order(product, 10)
        for state in ("open", "passed", "accepted", "failed"):
            check = other._pan_make_check({"title": state, "must_pass": True}, product)
            if state == "passed":
                check.action_pass()
            elif state != "open":
                check.action_fail()
            if state == "accepted":
                check.with_user(self.manager).sudo(False)._accept("Good enough")
        failed = other.pan_check_ids.filtered(lambda c: c.title == "failed")
        new = order.browse((order | other).action_merge()["res_id"])
        self.assertEqual(
            sorted(new.pan_check_ids.mapped("title")), ["Look", "failed", "open"]
        )
        self.assertEqual(set(new.pan_check_ids.mapped("state")), {"none"})
        self.assertEqual(new.pan_check_ids.origin_id, failed)

    def test_update_of_a_split_order(self):
        """A part whose goods were on the way to the failure location, with the check of its plan or without any."""
        path = "pan_quality_mrp/migrations/19.0.1.4.0/post-migration.py"
        with file_open(path) as file:
            code = {}
            exec(compile(file.read(), path, "exec"), code)  # noqa: S102
        for frequency, tied in itertools.product(("all", "random"), (False, True)):
            order = self._asked(frequency, "product")
            check = order.pan_check_ids
            self._fail(check, 3)
            rest = self._parts("split", order) - order
            lines = rest.move_finished_ids.move_line_ids
            self.assertEqual(lines.location_dest_id, self.stock)
            lines.location_dest_id = self.rejected
            if tied:
                # The line of the first part was moved as it was, with the check of that part.
                lines.write(
                    {
                        "pan_failed_check_id": check.id,
                        "pan_planned_dest_id": self.stock.id,
                    }
                )
            if frequency == "random":
                rest.pan_check_ids.sudo().unlink()
            self.env.flush_all()
            code["migrate"](self.env.cr, "19.0.1.3.0")
            self.assertEqual(lines.location_dest_id, self.stock)
            self.assertFalse(lines.pan_failed_check_id)
            self._todo(rest).action_pass()
            # The other part first: the other way around hides goods that are sent twice.
            self._close(rest)
            self._close(order)
            self._made(order.product_id, 10, 3)

    def test_team_in_an_engineering_change(self):
        """Only with Engineering Changes: the team of a step in a change stays, its checks get the usual one."""
        if "pan.plm.change" not in self.env:
            return
        other = self.env["res.company"].create({"name": "Other"})
        team = self.env["pan.quality.team"].create({"name": "Shared"})
        step = self._step(team_id=team.id)
        free = self._point(team_id=team.id)
        kind = self.env["pan.plm.type"].search([], limit=1)
        change = self.env["pan.plm.change"].create(
            {
                "name": "Better",
                "type_id": kind.id,
                "product_tmpl_id": self.table.product_tmpl_id.id,
                "bom_id": self.bom.id,
            }
        )
        change.action_start()
        team.company_id = other
        self.assertEqual(step.team_id, team)
        self.assertNotEqual(free.team_id, team)
        self.assertEqual(self._order().pan_check_ids.team_id, free.team_id)
