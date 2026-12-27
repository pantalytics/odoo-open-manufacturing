# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import json

from odoo.exceptions import AccessError, ValidationError
from odoo.tests import new_test_user, tagged

from .common import LabourCommon


@tagged("post_install", "-at_install")
class TestPrivacy(LabourCommon):
    """Who may not see the hourly cost of an employee does not get it here either."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.officer = new_test_user(
            cls.env, "sf_officer", "mrp.group_mrp_manager,hr.group_hr_user"
        )
        export = cls.env.ref("base.group_allow_export")
        (cls.operator | cls.boss).group_ids += export

    def setUp(self):
        super().setUp()
        self.order = self._order()
        self.saw = self.order.workorder_ids[0]
        self.time = self._time(self.saw, self.ann, 0, 1)

    def _report(self, user):
        report = self.env["report.mrp.report_mo_overview"].with_user(user)
        return report.get_report_values(self.order.id)["data"]

    def test_fields(self):
        self._close(self.order)
        for record, field in (
            (self.time, "pan_hourly_cost"),
            (self.saw, "pan_employee_costs_hour"),
            (self.saw, "pan_planned_costs_hour"),
            (self.ann, "hourly_cost"),
        ):
            for user in (self.operator, self.boss):
                Model = self.env[record._name].with_user(user)
                calls = [
                    lambda m=Model, r=record, f=field: m.browse(r.id).read([f]),
                    lambda m=Model, f=field: m.search([(f, ">", 1)]),
                    lambda m=Model, f=field: m.search([], order=f),
                    lambda m=Model, f=field: m.formatted_read_group([], [f]),
                    lambda m=Model, f=field: m.formatted_read_group(
                        [], [], [f"{f}:sum"]
                    ),
                    lambda m=Model, r=record, f=field: m.browse(r.id).export_data([f]),
                    lambda m=Model, r=record, f=field: m.browse(r.id).write({f: 1}),
                ]
                for call in calls:
                    # On a public employee Odoo does not even know the field.
                    with self.assertRaises(Exception) as refused:
                        call()
                    self.assertIsInstance(refused.exception, AccessError | ValueError)
                self.assertNotIn(field, Model.fields_get())
            value = record.with_user(self.officer).read([field])[0][field]
            self.assertAlmostEqual(value, 30)

    def test_by_the_way_of_the_time(self):
        for user in (self.operator, self.boss):
            Time = self.env["mrp.workcenter.productivity"].with_user(user)
            for path in (
                "pan_employee_id.hourly_cost",
                "workorder_id.pan_employee_costs_hour",
            ):
                with self.assertRaises(AccessError):
                    Time.search([(path, ">", 1)])

    def test_tablet(self):
        self.company.pan_shop_floor_sign_in = True
        ann = self.floor().sign_in(badge="BADGE1")["pass"]
        answers = [
            self.floor().home(ann),
            self.floor().orders(self.saw_center.id, ann),
            self.floor().workorder(self.saw.id, ann),
            self.floor().operators(),
        ]
        self.assertNotIn("cost", json.dumps(answers, default=str))

    def test_open_report(self):
        """The report of who may not see it is as if nobody was counted."""
        for user, cost in ((self.boss, 60), (self.operator, 60), (self.officer, 90)):
            operations = self._report(user)["operations"]
            self.assertAlmostEqual(operations["summary"]["real_cost"], cost)
            self.assertAlmostEqual(operations["details"][0]["real_cost"], cost)

    def test_closed_report(self):
        self._close(self.order)
        data = self._report(self.officer)
        line = data["operations"]["details"][1]
        self.assertEqual(line["name"], "Saw: Employee Cost")
        self.assertAlmostEqual(line["quantity"], 1)
        self.assertAlmostEqual(line["unit_cost"], 30)
        self.assertAlmostEqual(line["real_cost"], 30)
        self.assertAlmostEqual(data["operations"]["summary"]["real_cost"], 90)
        self.assertAlmostEqual(data["summary"]["real_cost"], 100)
        self.assertAlmostEqual(data["summary"]["unit_cost"], 20)
        for user in (self.boss, self.operator):
            data = self._report(user)
            self.assertEqual(len(data["operations"]["details"]), 2)
            self.assertAlmostEqual(data["summary"]["real_cost"], 70)
            self.assertAlmostEqual(data["summary"]["unit_cost"], 14)

    def test_printed_report(self):
        self._close(self.order)
        Report = self.env["ir.actions.report"]
        for user, there in ((self.boss, False), (self.officer, True)):
            html = Report.with_user(user)._render_qweb_html(
                "mrp.report_mo_overview",
                self.order.ids,
                {"realCosts": "1", "unfoldedIds": '["W"]'},
            )[0]
            self.assertEqual("Employee Cost" in str(html), there)

    def test_choose_and_close_without_rights_on_employees(self):
        self.saw_center.with_user(self.boss).pan_employee_cost = True
        order = self.order.with_user(self.operator)
        order.qty_producing = 5
        order.button_mark_done()
        self.assertAlmostEqual(self.order.move_finished_ids.value, 100)

    def test_operator_of_another_company(self):
        """Booking time for somebody they cannot see would show in the cost of the product what that person costs."""
        other = self.env["res.company"].create({"name": "Other"})
        self.env.user.company_ids |= other
        dan = self.env["hr.employee"].create(
            {"name": "Dan", "company_id": other.id, "hourly_cost": 77}
        )
        time = self._time(self.saw.with_user(self.operator), self.ann, 2, 3)
        with self.assertRaises(ValidationError) as refused:
            time.with_user(self.operator).pan_employee_id = dan
        self.assertIn("Choose an operator of", str(refused.exception))
        before = self.saw.time_ids
        self.assertIn(time, before)
        Time = self.env["mrp.workcenter.productivity"].with_user(self.operator)
        with self.assertRaises(ValidationError) as refused:
            Time.create(
                {
                    "workorder_id": self.saw.id,
                    "workcenter_id": self.saw_center.id,
                    "pan_employee_id": dan.id,
                    "date_start": self.begin,
                    "loss_id": self.env.ref("mrp.block_reason7").id,
                }
            )
        self.assertNotIn("Dan", str(refused.exception))
        self.assertEqual(self.saw.time_ids, before)
        self.assertEqual(time.pan_employee_id, self.ann)
        # Who has both companies may let Dan help out.
        self.operator.company_ids |= other
        time.with_user(self.operator).pan_employee_id = dan
        self.assertEqual(time.pan_employee_id, dan)

    def test_finish_for_another_company(self):
        """Somebody of a sister company ran past the expected time: who has only this company finishes it."""
        other = self.env["res.company"].create({"name": "Other"})
        dan = self.env["hr.employee"].create({"name": "Dan", "company_id": other.id})
        self.saw.duration_expected = 120
        self._time(self.saw, dan, 2, 0, date_end=False)
        self.saw.with_user(self.operator).button_finish()
        self.assertEqual(self.saw.state, "done")
        his = self.saw.time_ids.filtered(lambda time: time.pan_employee_id == dan)
        self.assertGreater(len(his), 1, "Odoo splits what is over the expected time.")
        self.assertTrue(all(his.mapped("date_end")))
