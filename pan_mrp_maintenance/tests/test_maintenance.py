# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from datetime import datetime, timedelta

from freezegun import freeze_time

from odoo import Command, fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import Form, TransactionCase, new_test_user, tagged

MONDAY = datetime(2035, 1, 1)  # far from every other order in the database


class MaintenanceCase(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, lang="en_US"))
        cls.company = cls.env.company
        # Monday to Friday, 8 to 12 and 13 to 17.
        cls.hours = cls.env["resource.calendar"].create(
            {
                "name": "Eight hours",
                "tz": "UTC",
                "attendance_ids": [
                    Command.create(
                        {
                            "name": f"{day} {start}",
                            "dayofweek": str(day),
                            "hour_from": start,
                            "hour_to": start + 4,
                            "day_period": "morning" if start == 8 else "afternoon",
                        }
                    )
                    for day in range(5)
                    for start in (8, 13)
                ],
            }
        )
        cls.saw, cls.saw_2 = cls.env["mrp.workcenter"].create(
            [
                {"name": name, "resource_calendar_id": cls.hours.id}
                for name in ("Saw", "Saw 2")
            ]
        )
        cls.planner = new_test_user(cls.env, "mm_planner", "mrp.group_mrp_user")
        cls.mechanic = new_test_user(
            cls.env, "mm_mechanic", "maintenance.group_equipment_manager"
        )
        cls.clerk = new_test_user(cls.env, "mm_clerk", "base.group_user")
        cls.table = cls.env["product.product"].create({"name": "Table"})
        cls.bom = cls.env["mrp.bom"].create(
            {
                "product_tmpl_id": cls.table.product_tmpl_id.id,
                "operation_ids": [
                    Command.create(
                        {
                            "name": "Sawing",
                            "workcenter_id": cls.saw.id,
                            "time_cycle_manual": 60,
                        }
                    )
                ],
            }
        )
        stages = cls.env["maintenance.stage"].search([])
        cls.done = stages.filtered("done")[0]
        cls.new, cls.busy = (stages - stages.filtered("done"))[:2]
        cls.new.pan_confirmed = False
        cls.busy.pan_confirmed = True

    def _request(self, user=None, **values):
        """Confirmed: its stage blocks the work center."""
        model = self.env["maintenance.request"].with_user(user or self.env.user)
        return model.create(
            {
                "name": "Blade",
                "pan_workcenter_id": self.saw.id,
                "stage_id": self.busy.id,
                **values,
            }
        )

    def _blocked(self, start=9, end=11, **values):
        times = {
            "schedule_date": MONDAY + timedelta(hours=start),
            "schedule_end": MONDAY + timedelta(hours=end),
        }
        return self._request(
            **{
                "maintenance_type": "preventive",
                "pan_block_workcenter": True,
                **times,
                **values,
            }
        )

    def _plan(self, quantity=1):
        """An order planned from Monday 8 o'clock: its work order."""
        order = self.env["mrp.production"].create(
            {
                "product_id": self.table.id,
                "product_qty": quantity,
                "date_start": MONDAY + timedelta(hours=8),
            }
        )
        order.action_confirm()
        order.button_plan()
        return order.workorder_ids

    def _planned(self, quantity=1):
        """When it is planned, in hours from that Monday, and it is taken out of the planning again."""
        workorder = self._plan(quantity)
        times = [
            (moment - MONDAY).total_seconds() / 3600
            for moment in (workorder.date_start, workorder.date_finished)
        ]
        center = workorder.workcenter_id
        workorder.production_id.button_unplan()
        return (*times, center)


@tagged("post_install", "-at_install")
class TestMaintenance(MaintenanceCase):
    # -- planning ------------------------------------------------------------------------------

    def test_planning_goes_around(self):
        with freeze_time("2034-12-28 08:00:00"):
            self.assertEqual(self._planned(2), (8, 10, self.saw))
            request = self._blocked(8, 11)
            self.assertEqual(self._planned(2), (11, 14, self.saw), "11-12 and 13-14")
            request.pan_block_workcenter = False
            self.assertEqual(self._planned(2), (8, 10, self.saw))
            request.pan_block_workcenter = True
            self.assertEqual(self._planned(2)[0], 11)

    def test_moves_with_the_request(self):
        """Another time, another work center, cancelled, reopened, done and deleted."""
        with freeze_time("2034-12-28 08:00:00"):
            request = self._blocked(8, 9)
            leave = request.pan_leave_id
            self.assertEqual(self._planned()[0], 9)
            request.schedule_date = MONDAY + timedelta(hours=8, minutes=30)
            self.assertEqual(
                (leave.date_from, leave.date_to),
                (request.schedule_date, request.schedule_end),
            )
            request.write(
                {
                    "schedule_date": MONDAY + timedelta(hours=8),
                    "schedule_end": MONDAY + timedelta(hours=10),
                }
            )
            self.assertEqual(self._planned()[0], 10)
            request.pan_workcenter_id = self.saw_2
            self.assertEqual(self._planned()[0], 8)
            request.pan_workcenter_id = self.saw
            self.assertEqual(self._planned()[0], 10)
            request.archive_equipment_request()
            self.assertEqual(self._planned()[0], 8)
            request.reset_equipment_request()
            self.assertEqual(self._planned()[0], 8, "a new request again")
            request.stage_id = self.busy
            self.assertEqual(self._planned()[0], 10)
            request.stage_id = self.done
            self.assertEqual(self._planned()[0], 8)
            request.stage_id = self.busy
            self.assertEqual(self._planned()[0], 10)
            leave = request.pan_leave_id
            request.unlink()
            self.assertFalse(leave.exists())
            self.assertEqual(self._planned()[0], 8)

    def test_other_hours(self):
        """The work center gets other working hours: it is still blocked."""
        with freeze_time("2034-12-28 08:00:00"):
            self._blocked(8, 10)
            self.saw.resource_calendar_id = self.hours.copy()
            self.assertEqual(self._planned()[0], 10)

    def test_alternative(self):
        self.saw.alternative_workcenter_ids = self.saw_2
        with freeze_time("2034-12-28 08:00:00"):
            self._blocked(8, 17)
            self.assertEqual(self._planned(), (8, 9, self.saw_2))

    def test_recurring(self):
        """Done: the next one is planned a week later and blocks when it is confirmed, and this one no more."""
        request = self._blocked(9, 11, recurring_maintenance=True)
        request.stage_id = self.done
        following = self.saw.pan_maintenance_ids - request
        self.assertEqual(len(following), 1)
        self.assertFalse(request.pan_leave_id)
        self.assertFalse(following.pan_leave_id)
        following.stage_id = self.busy
        self.assertEqual(
            (following.pan_leave_id.date_from, following.pan_leave_id.date_to),
            (MONDAY + timedelta(days=7, hours=9), MONDAY + timedelta(days=7, hours=11)),
        )
        self.assertEqual(following.pan_leave_id.resource_id, self.saw.resource_id)

    def test_what_was_planned_already(self):
        with freeze_time("2034-12-28 08:00:00"):
            workorder = self._plan(2)
        with freeze_time("2035-01-01 09:30:00"):
            request = self._blocked(10, 11)
            self.assertEqual(request.pan_planned_count, 0)
            request.unlink()
            request = self._blocked(9, 11)  # began already, so it is not moved
            self.assertEqual(request.pan_planned_count, 1)
            found = self.env["mrp.workorder"].search(
                request.action_pan_planned()["domain"]
            )
            self.assertEqual(found, workorder)
            request.pan_block_workcenter = False
            self.assertEqual(request.pan_planned_count, 0)

    # -- where ---------------------------------------------------------------------------------

    def test_where_the_equipment_stands(self):
        blade = self.env["maintenance.equipment"].create(
            {"name": "Blade", "pan_workcenter_id": self.saw.id}
        )
        self.assertEqual(self.saw.pan_equipment_ids, blade)
        with Form(self.env["maintenance.request"]) as form:
            form.name = "Blunt"
            form.equipment_id = blade
            self.assertEqual(form.pan_workcenter_id, self.saw)
        blade.pan_workcenter_id = self.saw_2
        self.assertEqual(form.record.pan_workcenter_id, self.saw, "where it was then")

    def test_from_an_order(self):
        order = self._plan().production_id.with_user(self.planner)
        with Form.from_action(
            self.env(user=self.planner), order.action_pan_request_maintenance()
        ) as form:
            form.name = "Blade"
        request = form.record
        self.assertEqual(request.pan_production_id, order)
        self.assertEqual(request.pan_workorder_id, order.workorder_ids)
        self.assertEqual(request.pan_workcenter_id, self.saw)
        self.assertEqual(order.pan_maintenance_count, 1)
        found = self.env["maintenance.request"].search(
            order.action_pan_maintenance()["domain"]
        )
        self.assertEqual(found, request)

    def test_failures(self):
        """Counted by hand: two failures 10 and 30 days after the start, repaired in 2 and 4 days."""
        start = fields.Date.to_date("2030-01-01")
        self.saw.pan_effective_date = start
        for day, repair in ((10, 2), (30, 4)):
            request = self._request(request_date=start + timedelta(days=day))
            request.stage_id = self.done
            request.close_date = start + timedelta(days=day + repair)
        self._request(request_date=start + timedelta(days=90))  # open
        self._request(maintenance_type="preventive").stage_id = self.done
        self.assertEqual(self.saw.pan_mtbf, 15)
        self.assertEqual(self.saw.pan_mttr, 3)
        self.assertEqual(self.saw.pan_latest_failure, start + timedelta(days=30))
        self.assertEqual(self.saw.pan_next_failure, start + timedelta(days=45))
        self.assertEqual(self.saw.pan_maintenance_open_count, 1)
        self.assertFalse(self.saw_2.pan_next_failure)

    def test_work_centers_in_maintenance(self):
        """Who has no rights in Manufacturing gets a form without its work orders and time."""
        action = "pan_mrp_maintenance.action_workcenters"
        menu = self.env.ref("pan_mrp_maintenance.menu_equipment_workcenters")
        self.env["maintenance.equipment"].create(
            {"name": "Blade", "pan_workcenter_id": self.saw.id}
        )
        for user, own in ((self.planner, False), (self.mechanic, True)):
            env = self.env(user=user)
            self.assertIn(menu.id, env["ir.ui.menu"]._visible_menu_ids())
            found = env.ref(action).sudo(False).with_user(user).run()
            self.assertEqual(found["res_model"], "mrp.workcenter")
            self.assertEqual(
                found["id"]
                == self.env.ref("pan_mrp_maintenance.action_workcenter_mechanic").id,
                own,
            )
            views = env["mrp.workcenter"].get_views(found["views"])["views"]
            for view in ("list", "form"):
                names = views[view]["arch"]
                self.assertEqual("workcenter_load" in names, not own and view == "form")
        self.assertNotIn(
            menu.id, self.env["ir.ui.menu"].with_user(self.clerk)._visible_menu_ids()
        )

    # -- rights --------------------------------------------------------------------------------

    def test_who(self):
        request = self._request(self.planner)
        self.assertEqual(self.saw.with_user(self.planner).pan_mtbf, 0)
        other = self._request(self.mechanic)
        self.assertEqual(other.with_user(self.planner).name, "Blade")
        other.with_user(self.mechanic).write(
            {"schedule_date": MONDAY, "pan_block_workcenter": True}
        )
        self.assertTrue(other.pan_leave_id)
        with self.assertRaises(AccessError):
            request.with_user(self.clerk).name = "Mine"
        for values in ({"pan_block_workcenter": True},):
            with self.assertRaises(AccessError):
                self._request(self.clerk, **values)
        desk = self.env["maintenance.request"].create({"name": "Desk"})
        with self.assertRaises(AccessError):
            desk.with_user(self.planner).check_access("read")

    def _of_technician(self, **values):
        """A request for somebody who works with neither Manufacturing nor Maintenance."""
        request = self._blocked(9, 11, user_id=self.clerk.id, **values)
        return request, request.with_user(self.clerk)

    def test_technician_finishes_what_repeats(self):
        for confirmed in (False, True):
            self.new.pan_confirmed = confirmed
            request, own = self._of_technician(recurring_maintenance=True)
            before = self.env["maintenance.request"].search([])
            self.env.invalidate_all()  # as in a request of its own
            own.stage_id = self.done
            following = self.env["maintenance.request"].search([]) - before
            self.assertEqual(len(following), 1)
            self.assertTrue(following.pan_block_workcenter)
            self.assertEqual(bool(following.pan_leave_id), confirmed)
            self.assertFalse(request.pan_leave_id)
        with self.assertRaisesRegex(AccessError, "not allowed to block"):
            own.copy()

    def test_marker_cannot_be_sent(self):
        """As over RPC: whatever is in the context, any other value than ours says nothing."""
        for value in (True, 1, "OURS", {}):
            with self.assertRaisesRegex(AccessError, "not allowed to block"):
                self.env["maintenance.request"].with_user(self.clerk).with_context(
                    pan_repeat=value
                ).create(
                    {
                        "name": "Mine",
                        "user_id": self.clerk.id,
                        "pan_block_workcenter": True,
                    }
                )

    def test_default_blocks_as_well(self):
        model = self.env["maintenance.request"].with_user(self.clerk)
        with (
            self.assertRaisesRegex(AccessError, "not allowed to block"),
            self.cr.savepoint(),
        ):
            model.with_context(default_pan_block_workcenter=True).create(
                {
                    "name": "Mine",
                    "user_id": self.clerk.id,
                    "pan_workcenter_id": self.saw.id,
                    "schedule_date": MONDAY,
                    "schedule_end": MONDAY + timedelta(days=300),
                }
            )
        self.assertFalse(self.saw.pan_maintenance_ids)
        self.assertTrue(model.create({"name": "Mine", "user_id": self.clerk.id}))

    def test_technician_does_not_move_a_block(self):
        blade = self.env["maintenance.equipment"].create(
            {"name": "Blade", "pan_workcenter_id": self.saw_2.id}
        )
        blade.message_subscribe(self.clerk.partner_id.ids)
        request, own = self._of_technician()
        why = "not allowed to block"
        for values, message in (
            ({"schedule_date": MONDAY}, why),
            ({"schedule_end": MONDAY + timedelta(days=300)}, why),
            ({"recurring_maintenance": True}, why),
            ({"equipment_id": blade.id}, ""),  # may not read work centers either
            ({"pan_workcenter_id": self.saw_2.id}, ""),
        ):
            self.env.invalidate_all()
            with (
                self.assertRaisesRegex(AccessError, message),
                self.cr.savepoint(),
            ):
                own.write(values)
        own.write({"description": "Sharp again"})
        own.stage_id = self.done
        self.assertFalse(request.pan_leave_id)
        with (
            self.assertRaisesRegex(AccessError, "not allowed to block"),
            self.cr.savepoint(),
        ):
            own.stage_id = self.busy  # blocks again
        plain = self._request(user_id=self.clerk.id).with_user(self.clerk)
        self.env.invalidate_all()
        plain.schedule_date = MONDAY
        plain.stage_id = self.new
        plain.stage_id = self.busy

    def test_technician_does_not_confirm_a_block(self):
        request, own = self._of_technician(stage_id=self.new.id)
        with (
            self.assertRaisesRegex(AccessError, "not allowed to block"),
            self.cr.savepoint(),
        ):
            own.stage_id = self.busy
        self.assertFalse(request.pan_leave_id)
        request.with_user(self.mechanic).stage_id = self.busy
        self.assertTrue(request.pan_leave_id)
        request.archive_equipment_request()
        with (
            self.assertRaisesRegex(AccessError, "not allowed to block"),
            self.cr.savepoint(),
        ):
            own.archive = False

    def test_companies_apart(self):
        abroad = self.env["res.company"].create({"name": "Abroad"})
        self.env.user.company_ids |= abroad
        there = (
            self.env["mrp.workcenter"]
            .with_company(abroad)
            .create({"name": "There", "company_id": abroad.id})
        )
        with self.assertRaises(UserError):
            self._request(pan_workcenter_id=there.id)
        with self.assertRaises(UserError):
            self.env["maintenance.equipment"].create(
                {"name": "Lathe", "pan_workcenter_id": there.id}
            )
        team = self.env["maintenance.team"].create(
            {"name": "There", "company_id": abroad.id}
        )
        request = self._blocked(
            company_id=abroad.id,
            pan_workcenter_id=there.id,
            maintenance_team_id=team.id,
        )
        self.assertEqual(request.pan_leave_id.company_id, abroad)
        with self.assertRaises(AccessError):
            request.with_user(self.planner).check_access("read")
