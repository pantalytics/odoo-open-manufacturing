# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.tests import new_test_user, tagged
from odoo.tools import mute_logger

from .common import LabourCommon


@tagged("post_install", "-at_install")
class TestPlannedPeople(LabourCommon):
    """Sawing takes an hour per order, whatever its size, and two people of 25.00 are planned for it. A bill of
    materials for one table: 2 wood, 60.00 of the saw and 50.00 of people."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.bom = cls.table.bom_ids
        cls.sawing = cls.bom.operation_ids[0]
        cls.sawing.write({"time_cycle_manual": 60, "pan_employee_ratio": 2})
        cls.bom.operation_ids[1].time_cycle_manual = 60
        cls.saw_center.pan_cost_per_employee = 25
        cls.officer = new_test_user(
            cls.env, "sf_officer", "mrp.group_mrp_manager,hr.group_hr_user"
        )

    def _bom_price(self):
        return self.table._compute_bom_price(self.bom)

    def _report(self, order, user):
        model = self.env["report.mrp.report_mo_overview"].with_user(user)
        return model._get_report_data(order.id)

    def test_bill_of_materials(self):
        self.assertAlmostEqual(self._bom_price(), 2 + 60 + 2 * 25)
        self.sawing.pan_employee_ratio = 0.5
        self.assertAlmostEqual(self._bom_price(), 2 + 60 + 12.5)
        self.table.action_bom_cost()
        self.assertAlmostEqual(self.table.standard_price, 74.5)
        data = self.env["report.mrp.report_bom_structure"]._get_report_data(self.bom.id)
        self.assertAlmostEqual(data["lines"]["operations_cost"], 60 + 12.5)

    def test_not_filled_in(self):
        """As it was: a bill of materials is without people, and an order is planned at what they cost."""
        self.saw_center.pan_cost_per_employee = 0
        self.assertAlmostEqual(self._bom_price(), 2 + 60)
        order = self._order(quantity=1)
        sawing = order.workorder_ids[0]
        sawing.pan_assigned_employee_ids = self.ann
        self.assertAlmostEqual(
            sawing.with_user(self.officer)._compute_expected_operation_cost(), 60 + 30
        )
        self.saw_center.write({"pan_cost_per_employee": 25, "pan_employee_cost": False})
        self.assertAlmostEqual(self._bom_price(), 2 + 60)

    def test_real_cost_is_of_who_worked(self):
        """Planned at 25.00 for each of two, done by Ann in half an hour: her 30.00 an hour counts."""
        order = self._order(quantity=1)
        self._time(order.workorder_ids[0], self.ann, 0, 0.5)
        self.assertAlmostEqual(self._close(order).value, 2 + 30 + 15)

    def test_same_for_everybody(self):
        self.saw_center.pan_same_cost = True
        order = self._order(quantity=1)
        sawing = order.workorder_ids[0]
        self._time(sawing, self.ann, 0, 1)
        self._time(sawing, self.bob, 0, 2)
        self._time(sawing, None, 2, 3)  # nobody known: only the saw
        value = self._close(order).value
        self.assertAlmostEqual(value, 2 + 3 * 60 + 3 * 25)
        # Closed is closed.
        self.saw_center.write({"pan_cost_per_employee": 100, "pan_same_cost": False})
        self.assertAlmostEqual(sawing._cal_cost(), 3 * 60 + 3 * 25)
        self.assertAlmostEqual(order.move_finished_ids.value, value)
        self.saw_center.pan_same_cost = True
        self.assertAlmostEqual(sawing._cal_cost(), 3 * 60 + 3 * 25)

    def test_done_before(self):
        """An order that closed at the cost of each employee keeps it when the work center gets one for all."""
        self.saw_center.pan_cost_per_employee = 0
        order = self._order(quantity=1)
        sawing = order.workorder_ids[0]
        self._time(sawing, self.ann, 0, 1)
        value = self._close(order).value
        self.saw_center.write({"pan_cost_per_employee": 100, "pan_same_cost": True})
        self.assertAlmostEqual(sawing._cal_cost(), 60 + 30)
        self.assertAlmostEqual(order.move_finished_ids.value, value)
        self.assertAlmostEqual(value, 2 + 60 + 30)
        self.assertAlmostEqual(sawing._pan_planned_per_hour(), 30)

    def test_operation_that_counts_as_planned(self):
        """Cost based on the planned time: two people of 25.00 for the planned hour, whoever it was and how long."""
        self.sawing.cost_mode = "estimated"
        order = self._order(quantity=1)
        sawing = order.workorder_ids[0]
        self._time(sawing, self.ann, 0, 3)
        value = self._close(order).value
        self.assertAlmostEqual(value, 2 + 60 + 50)
        self.saw_center.pan_cost_per_employee = 100
        self.assertAlmostEqual(sawing._cal_cost(), 60 + 50)

    def test_report(self):
        """The three columns, against sums of our own. Who may not see what people cost gets none of it in any."""
        order = self._order(quantity=1)
        expected = {self.officer: (112, 112, 0), self.boss: (62, 62, 0)}
        for user, (planned, bom, _real) in expected.items():
            summary = self._report(order, user)["summary"]
            self.assertAlmostEqual(summary["mo_cost"], planned, msg=user.login)
            self.assertAlmostEqual(summary["bom_cost"], bom, msg=user.login)
        self._time(order.workorder_ids[0], self.ann, 0, 0.5)
        value = self._close(order).value
        self.assertAlmostEqual(value, 2 + 30 + 15)
        self.saw_center.pan_cost_per_employee = 99  # of later orders
        for user, amounts in {
            self.officer: (112, 47),
            self.boss: (62, 32),
        }.items():
            data = self._report(order, user)
            summary = data["summary"]
            self.assertAlmostEqual(summary["mo_cost"], amounts[0], msg=user.login)
            self.assertAlmostEqual(summary["real_cost"], amounts[1], msg=user.login)
        lines = self._report(order, self.officer)["operations"]["details"]
        saw, people = lines[:2]
        self.assertAlmostEqual(saw["bom_cost"], 60)
        self.assertAlmostEqual(people["bom_cost"], 2 * 99, msg="the bill of now")
        self.assertAlmostEqual(people["mo_cost"], 50)
        self.assertAlmostEqual(people["real_cost"], 15)

    def test_labour_entry(self):
        """What goes to stock leaves the expenses, once."""
        entry = self._entry_of_labour(pan_cost_per_employee=25, pan_same_cost=True)
        self.assertEqual(len(entry), 1)
        self.assertAlmostEqual(sum(entry.line_ids.mapped("debit")), 60 + 25)

    @mute_logger("odoo.sql_db")
    def test_never_negative(self):
        for record, values in (
            (self.saw_center, {"pan_cost_per_employee": -1}),
            (self.sawing, {"pan_employee_ratio": -1}),
        ):
            with self.assertRaises(Exception), self.env.cr.savepoint():
                record.write(values)
                record.flush_recordset()
