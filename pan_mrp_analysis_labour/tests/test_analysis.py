# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import random

from odoo.addons.pan_mrp_analysis.tests.common import AnalysisCommon
from odoo.exceptions import AccessError
from odoo.tests import new_test_user, tagged
from odoo.tools import SQL


@tagged("post_install", "-at_install")
class TestAnalysisLabour(AnalysisCommon):
    """An hour of Ann is 30.00 and of Bob 20.00."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.user.group_ids += cls.env.ref("hr.group_hr_user")
        cls.ann, cls.bob = cls.env["hr.employee"].create(
            [
                {"name": "Ann", "hourly_cost": 30},
                {"name": "Bob", "hourly_cost": 20},
            ]
        )
        cls.saw.pan_employee_cost = True
        cls.manager = new_test_user(
            cls.env, "analysis", "mrp.group_mrp_manager,stock.group_stock_manager"
        )

    def _work(self, order, employee, start, end, **vals):
        return self._time(
            order.workorder_ids[:1], start, end, pan_employee_id=employee.id, **vals
        )

    def _compare_people(self, order):
        """The report of the order, and the cost the work order itself says."""
        people = sum(order.workorder_ids.mapped(lambda w: w._pan_labour_cost()))
        line = self._compare(order, people)
        self.assertAlmostEqual(line.employee_cost, people, 6)
        return line

    def test_people(self):
        order = self._order(5)
        self._work(order, self.ann, 0, 1)
        self._work(order, self.bob, 0, 1)
        self._close(order)
        line = self._compare_people(order)
        self.assertAlmostEqual(line.employee_cost, 50)
        self.assertAlmostEqual(line.unit_employee_cost, 10)
        self.assertAlmostEqual(line.total_cost, 30 + 60 + 50)
        self.assertAlmostEqual(line.total_cost, order.move_finished_ids.value)
        self.ann.hourly_cost = 100
        self.assertAlmostEqual(self._compare_people(order).employee_cost, 50)

    def test_who_may_not_see_it(self):
        """No amount has it in: what is left cannot be subtracted."""
        order = self._order(5)
        self._work(order, self.ann, 0, 1)
        self._close(order)
        order = order.with_user(self.manager)
        Analysis = self.env["pan.mrp.analysis"].with_user(self.manager)
        line = Analysis.browse(order.id)
        self.assertAlmostEqual(line.total_cost, 30 + 60)
        self.assertAlmostEqual(line.unit_cost, 18)
        self.assertAlmostEqual(line.sudo().total_cost, 30 + 60)
        report = self.env["report.mrp.report_mo_overview"].with_user(self.manager)
        self.assertAlmostEqual(
            report._get_report_data(order.id)["summary"]["real_cost"], 90
        )
        self.assertNotIn("employee_cost", Analysis.fields_get())
        with self.assertRaises(AccessError):
            line.read(["employee_cost"])
        for name in ("employee_cost:sum", "unit_employee_cost:avg"):
            with self.assertRaises(AccessError):
                Analysis.formatted_read_group([], [], [name])
        with self.assertRaises(AccessError):
            Analysis.search([("employee_cost", ">", 20)])
        with self.assertRaises(AccessError):
            Analysis.search([], order="employee_cost")

    def test_expected_time(self):
        self.bom.operation_ids.cost_mode = "estimated"
        order = self._order(6)
        self._work(order, self.bob, 0, 3)
        self._close(order)
        self.assertAlmostEqual(self._compare_people(order).employee_cost, 20)

    def test_one_cost_for_all(self):
        """25.00 for each of two people planned: at the planned time, and by the hours worked."""
        self.saw.write({"pan_cost_per_employee": 25, "pan_same_cost": True})
        self.bom.operation_ids.pan_employee_ratio = 2
        worked = self._order(5)
        self.bom.operation_ids.cost_mode = "estimated"
        planned = self._order(5)
        for begin, order in ((0, worked), (3, planned)):
            self._work(order, self.ann, begin, begin + 3)
            self._close(order)
        self.saw.pan_cost_per_employee = 99
        self.assertAlmostEqual(self._compare_people(worked).employee_cost, 3 * 25)
        hours = planned.workorder_ids.duration_expected / 60
        self.assertGreater(hours, 0)
        line = self._compare_people(planned)
        self.assertAlmostEqual(line.employee_cost, hours * 2 * 25)

    def test_two_orders_at_once(self):
        """Half an hour each, and typed hours are shared with nothing."""
        first, second = self._order(5), self._order(5)
        self._work(first, self.ann, 0, 1)
        self._work(second, self.ann, 0, 1)
        self._work(second, self.ann, 0, 1, pan_is_filled_in=True)
        self._close(first)
        self._close(second)
        self.assertAlmostEqual(self._compare_people(first).employee_cost, 15)
        self.assertAlmostEqual(self._compare_people(second).employee_cost, 30)

    def test_clocks_of_others(self):
        """Ann works here from 0 to 2 at 30.00. Shared: from 1 with a clock elsewhere that still runs. Not shared: one that
        ends before it starts, typed hours, the clock of Bob, and one that starts when this one ends. 30 + 15."""
        order, other = self._order(5), self._order(5)
        self._work(order, self.ann, 0, 2)
        self._work(other, self.ann, 1.5, 0.5)
        self._work(other, self.ann, 0, 2, pan_is_filled_in=True)
        self._work(other, self.bob, 0, 2)
        self._work(other, self.ann, 2, 3)
        self._work(self._order(5), self.ann, 1, 1, date_end=False)
        self._close(order)
        self.assertAlmostEqual(self._compare_people(order).employee_cost, 45)

    def test_index(self):
        """What people did elsewhere is found with the index: without it each order reads all clocks."""
        order = self._order(5)
        self._work(order, self.ann, 0, 1)
        self._close(order)
        self.env.flush_all()
        query = (
            self.env["pan.mrp.analysis"]._search([]).select(SQL("SUM(employee_cost)"))
        )
        self.env.cr.execute("SET LOCAL enable_seqscan = off")
        self.env.cr.execute(SQL("EXPLAIN %s", query))
        plan = "\n".join(line for (line,) in self.env.cr.fetchall())
        found = plan.split("mrp_workcenter_productivity_pan_ran_idx")
        self.assertGreater(len(found), 1, plan)
        condition = found[1].split("Index Cond:")[1].split("\n")[0]
        self.assertIn("int4range", condition)
        self.assertIn("tsrange", condition)

    def test_random_people(self):
        rnd = random.Random(7)
        orders = [self._order(3) for _turn in range(6)]
        for order in orders:
            for _time in range(rnd.randint(1, 5)):
                start = rnd.randint(0, 12) / 4
                self._work(
                    order,
                    rnd.choice([self.ann, self.bob]),
                    start,
                    start + rnd.randint(1, 8) / 4,
                    pan_is_filled_in=rnd.random() < 0.2,
                )
        running = self._order(3)
        self._work(running, self.ann, 1, 1, date_end=False)
        for order in orders:
            self._close(order)
        self.ann.hourly_cost = 77
        # Corrected by another operator after the close: at the cost of now.
        orders[0].workorder_ids.time_ids[:1].pan_employee_id = self.bob
        total = sum(self._compare_people(order).employee_cost for order in orders)
        self.assertTrue(total)
        [(grouped, unit)] = self.env["pan.mrp.analysis"]._read_group(
            [("id", "in", [order.id for order in orders])],
            [],
            ["employee_cost:sum", "unit_employee_cost:avg"],
        )
        self.assertAlmostEqual(grouped, total, 6)
        self.assertAlmostEqual(unit, total / 18, 6)
