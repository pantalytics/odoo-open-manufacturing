# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from datetime import timedelta

from odoo import Command, fields
from odoo.tests import Form, tagged

from .common import LabourCommon


@tagged("post_install", "-at_install")
class TestLabour(LabourCommon):
    def setUp(self):
        super().setUp()
        self.order = self._order()
        self.saw = self.order.workorder_ids[0]

    def test_value_of_what_is_made(self):
        """5 tables: 10 of wood, an hour of the saw and one of Ann."""
        self._time(self.saw, self.ann, 0, 1)
        finished = self._close(self.order)
        self.assertAlmostEqual(finished.value, 10 + 60 + 30)
        self.assertAlmostEqual(self.table.standard_price, 20)

    def test_not_chosen(self):
        self.saw_center.pan_employee_cost = False
        self._time(self.saw, self.ann, 0, 1)
        self.assertAlmostEqual(self._close(self.order).value, 10 + 60)
        # Chosen later: what is closed stays as it is.
        self.saw_center.pan_employee_cost = True
        self.assertAlmostEqual(self.saw._cal_cost(), 60)

    def test_two_people_at_once(self):
        """Two hours of people, one of the machine."""
        self._time(self.saw, self.ann, 0, 1)
        self._time(self.saw, self.bob, 0, 1)
        self.assertAlmostEqual(self.saw._cal_cost(), 60 + 30 + 20)
        self._time(self.saw, self.bob, 1, 1.5)
        self.assertAlmostEqual(self.saw._cal_cost(), 90 + 30 + 30)

    def test_one_person_never_twice(self):
        """Not by times of their own that overlap, and not by two work orders at once."""
        self._time(self.saw, self.ann, 0, 1)
        self._time(self.saw, self.ann, 0.5, 1.5)
        self.assertAlmostEqual(self.saw._pan_labour()[1], 45)
        other = self._order().workorder_ids[0]
        self._time(other, self.ann, 1, 2)
        costs = [w._pan_labour()[1] for w in (self.saw, other)]
        self.assertAlmostEqual(costs[0], 30 + 7.5)
        self.assertAlmostEqual(costs[1], 7.5 + 15)
        # Bob beside them takes nothing of that.
        self._time(other, self.bob, 0, 2)
        self.assertAlmostEqual(self.saw._pan_labour()[1], 37.5)

    def test_time_that_still_runs_elsewhere(self):
        self._time(self.saw, self.ann, 0, 1)
        other = self._order().workorder_ids[0]
        self._time(other, self.ann, 0, 1, date_end=False)
        self.assertAlmostEqual(self.saw._pan_labour()[1], 15)
        self.assertAlmostEqual(other._pan_labour()[1], 0, msg="it did not end")

    def test_later_raise(self):
        self._time(self.saw, self.ann, 0, 1)
        self.ann.hourly_cost = 40
        self.assertAlmostEqual(self.saw._cal_cost(), 100, msg="it is still open")
        value = self._close(self.order).value
        self.ann.hourly_cost = 100
        self.assertAlmostEqual(self.saw._cal_cost(), 100)
        self.assertAlmostEqual(value, 10 + 100)
        self.assertAlmostEqual(self.order.move_finished_ids.value, value)

    def test_corrected_before_the_close(self):
        time = self._time(self.saw, self.ann, 0, 3)
        self.saw.button_finish()
        time.date_end = self.begin + timedelta(hours=1)
        time.pan_employee_id = self.bob
        self.assertAlmostEqual(self._close(self.order).value, 10 + 60 + 20)

    def test_corrected_after_the_close(self):
        """The report follows, at the cost of then. The value of the product is booked, as in Odoo."""
        time = self._time(self.saw, self.ann, 0, 1)
        value = self._close(self.order).value
        self.ann.hourly_cost = 100
        time.date_end = self.begin + timedelta(hours=2)
        self.assertAlmostEqual(self.saw._pan_labour()[1], 60)
        self._time(self.saw, self.bob, 2, 3)
        self.assertAlmostEqual(self.saw._pan_labour()[1], 80)
        time.pan_employee_id = self.bob
        self.assertAlmostEqual(self.saw._pan_labour()[1], 60)
        self.assertAlmostEqual(self.order.move_finished_ids.value, value)

    def test_nobody_known(self):
        """Without an operator only the machine counts, until somebody says who it was."""
        time = self._time(self.saw, False, 0, 1)
        self.assertAlmostEqual(self.saw._cal_cost(), 60)
        time.pan_employee_id = self.ann
        self.assertAlmostEqual(self.saw._cal_cost(), 90)

    def test_hours_filled_in(self):
        """Real Duration typed on the work order: of the only one who worked, or who was asked to."""
        self.saw.duration = 30
        self.assertFalse(self.saw.time_ids.pan_employee_id)
        self._time(self.saw, self.ann, 0, 1)
        self.saw.duration = 120
        self.assertAlmostEqual(self.saw._pan_labour()[1], 45)
        self._time(self.saw, self.bob, 5, 6)
        self.saw.duration = 240
        self.assertAlmostEqual(self.saw._pan_labour()[1], 65)
        other = self._order().workorder_ids[0]
        other.pan_assigned_employee_ids = self.bob
        other.duration_expected = 60
        # Nobody clocked: Odoo books the expected time when the order closes.
        value = self._close(other.production_id).value
        self.assertAlmostEqual(value, 10 + 60 + 20)
        self.ann.hourly_cost = self.bob.hourly_cost = 1
        self.assertAlmostEqual(other._cal_cost(), 80)

    def test_time_nobody_clocked(self):
        """Odoo books the expected time of all of them as one that ends now. That says nothing about when they were done:
        an hour each is an hour each, also beside a clock that runs elsewhere."""
        self.paint_center.pan_employee_cost = True
        other = self._order()
        works = (self.order | other).workorder_ids
        works.write(
            {
                "pan_assigned_employee_ids": [Command.set(self.ann.ids)],
                "duration_expected": 60,
            }
        )
        running = self._order().workorder_ids[0]
        self._time(running, self.ann, 0, 1, date_end=False)
        for order in self.order | other:
            self.assertAlmostEqual(self._close(order).value, 10 + 60 + 2 * 30)
        for work in works:
            self.assertAlmostEqual(work._pan_labour()[0], 1)
        # And it takes nothing of who did clock at that moment.
        end = works[0].time_ids.date_end
        clocked = self._order().workorder_ids[0]
        self._time(
            clocked, self.ann, 0, 0, date_start=end - timedelta(hours=1), date_end=end
        )
        running.time_ids.unlink()
        self.assertAlmostEqual(clocked._pan_labour()[1], 30)

    def test_started_in_the_office(self):
        self.ann.user_id = self.boss
        self.saw.with_user(self.boss).button_start()
        self.assertEqual(self.saw.time_ids.pan_employee_id, self.ann)

    def test_at_the_tablet(self):
        self.company.pan_shop_floor_sign_in = True
        ann = self.floor().sign_in(badge="BADGE1")["pass"]
        bob = self.floor().sign_in(badge="BADGE2")["pass"]
        self.saw.duration_expected = 10
        self.ok(self.saw, "start", operator=ann, age=3600)
        self.ok(self.saw, "start", operator=bob, age=1800)
        self.ok(self.saw, "done", operator=ann, qty=5, seen=0)
        self.assertAlmostEqual(self.saw._pan_labour()[1], 30 + 10, delta=0.2)

    def test_expected_time(self):
        """An operation that counts its expected time: who worked, who was asked to, or who can work there."""
        self.saw.write({"cost_mode": "estimated", "duration_expected": 120})
        self.saw.button_start()
        self.saw.time_ids.unlink()
        self.assertAlmostEqual(self.saw._cal_cost(), 120)
        self.saw_center.pan_employee_ids = self.ann | self.bob
        self.assertAlmostEqual(self.saw._cal_cost(), 120 + 50)
        self.bob.active = False
        self.assertAlmostEqual(self.saw._cal_cost(), 120 + 60, msg="who is there")
        self.bob.active = True
        self.saw.pan_assigned_employee_ids = self.ann
        self.assertAlmostEqual(self.saw._cal_cost(), 120 + 60)
        self._time(self.saw, self.ann, 0, 1)
        self._time(self.saw, self.bob, 0, 1)
        self.assertAlmostEqual(self.saw._cal_cost(), 120 + 100)
        self.assertAlmostEqual(self._close(self.order).value, 10 + 220)
        self.ann.hourly_cost = 1000
        self.assertAlmostEqual(self.saw._cal_cost(), 220)

    def test_cost_until_a_date(self):
        """What is in progress at the end of a month."""
        self._time(self.saw, self.ann, 0, 1)
        self._time(self.saw, self.bob, 5, 6)
        until = self.begin + timedelta(hours=2)
        self.assertAlmostEqual(self.saw._cal_cost(until), 90)

    def test_cancelled(self):
        self._time(self.saw, self.ann, 0, 1)
        self.order.action_cancel()
        self.ann.hourly_cost = 100
        self.assertAlmostEqual(self.saw._pan_labour()[1], 30)

    def test_cancelled_while_it_runs(self):
        """Three hours where one was expected: Odoo makes two lines of the clock when it stops."""
        self.saw.duration_expected = 60
        self._time(self.saw, self.ann, 0, 1, date_end=False)
        self.saw.time_ids.date_start = fields.Datetime.now() - timedelta(hours=3)
        self.order.action_cancel()
        self.assertEqual(len(self.saw.time_ids), 2)
        self.assertAlmostEqual(self.saw._pan_labour()[1], 90, delta=0.1)
        self.assertAlmostEqual(self.saw.pan_employee_costs_hour, 30, delta=0.1)

    def test_backorder(self):
        """The rest has its own time, and starts with nothing."""
        self._time(self.saw, self.ann, 0, 1)
        with Form(self.order) as form:
            form.qty_producing = 2
        action = self.order.button_mark_done()
        wizard = self.env["mrp.production.backorder"].with_context(action["context"])
        Form(wizard).save().action_backorder()
        made = self.order.move_finished_ids
        self.assertEqual((self.order.state, made.mapped("state")), ("done", ["done"]))
        self.assertAlmostEqual(made.value, 4 + 90)
        rest = self.order.production_group_id.production_ids - self.order
        self.assertAlmostEqual(rest.workorder_ids[0]._cal_cost(), 0)
        self._time(rest.workorder_ids[0], self.bob, 4, 5)
        self.assertAlmostEqual(self._close(rest).value, 6 + 80)

    def test_labour_entry_once(self):
        """The journal entry of Odoo has the people in it, and there is one."""
        company = self.env["res.company"].create({"name": "With accounts"})
        self.env["account.chart.template"]._load(
            "generic_coa", company, install_demo=False
        )
        self.env.user.company_ids |= company
        env = self.env(context=dict(self.env.context, allowed_company_ids=company.ids))
        table = self.table.with_env(env)
        account = env["account.account"].create(
            {"name": "Production", "code": "100199", "account_type": "asset_current"}
        )
        table.categ_id.write(
            {"property_cost_method": "average", "property_valuation": "real_time"}
        )
        table.property_stock_production.valuation_account_id = account
        self.wood.with_env(env).standard_price = 1
        center = env["mrp.workcenter"].create(
            {"name": "Press", "costs_hour": 60, "pan_employee_cost": True}
        )
        ann = env["hr.employee"].create({"name": "Cor", "hourly_cost": 30})
        operation = {"name": "Pressing", "workcenter_id": center.id}
        bom = self._bom(
            table, company_id=company.id, operation_ids=[Command.create(operation)]
        )
        order = env["mrp.production"].create(
            {"product_id": table.id, "product_qty": 5, "bom_id": bom.id}
        )
        order.action_confirm()
        self._time(order.workorder_ids, ann, 0, 1, company_id=company.id)
        self._close(order)
        entry = env["account.move"].search([("ref", "=", f"{order.name} - Labour")])
        self.assertEqual(len(entry), 1)
        self.assertAlmostEqual(sum(entry.line_ids.mapped("debit")), 90)

    def test_other_currency(self):
        """An employee of a company with another currency helps out."""
        currency = self.env["res.currency"].create(
            {
                "name": "PTC",
                "symbol": "p",
                "rate_ids": [Command.create({"name": "2020-01-01", "rate": 4})],
            }
        )
        company = self.env["res.company"].create(
            {"name": "Other", "currency_id": currency.id}
        )
        cor = self.env["hr.employee"].create(
            {"name": "Cor", "company_id": company.id, "hourly_cost": 100}
        )
        here = self.company.currency_id
        here.rate_ids.unlink()
        self._time(self.saw, cor, 0, 1)
        self.assertAlmostEqual(self.saw._pan_labour()[1], 25)
        self._close(self.order)
        currency.rate_ids.rate = 1
        self.assertAlmostEqual(self.saw._pan_labour()[1], 25)
        self.assertLessEqual(self.saw.time_ids[0].date_end, fields.Datetime.now())
