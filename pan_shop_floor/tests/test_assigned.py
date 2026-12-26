# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from unittest.mock import patch

from odoo.exceptions import ValidationError
from odoo.tests import Form, tagged

from .common import ShopFloorCommon


@tagged("post_install", "-at_install")
class TestAssigned(ShopFloorCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.ann, cls.bob = cls.env["hr.employee"].create(
            [
                {"name": "Ann", "barcode": "BADGE1", "user_id": cls.operator.id},
                {"name": "Bob", "barcode": "BADGE2"},
            ]
        )

    def setUp(self):
        super().setUp()
        self.order = self._order()
        self.saw, self.paint = self.order.workorder_ids

    def _pass(self, badge):
        return self.floor().sign_in(badge=badge)["pass"]

    def _assign(self, workorder, employees):
        workorder.with_user(self.boss).pan_assigned_employee_ids = employees

    def test_planner_assigns(self):
        """From the work order, several in the list at once, and from the order."""
        planner = self.env(user=self.boss)
        with Form(self.saw.with_env(planner)) as form:
            form.pan_assigned_employee_ids.add(self.ann)
        self.assertEqual(self.saw.pan_assigned_employee_ids, self.ann)
        self._assign(self.order.workorder_ids, self.ann | self.bob)
        self.assertEqual(self.paint.pan_assigned_employee_ids, self.ann | self.bob)
        with (
            Form(self.order.with_env(planner)) as form,
            form.workorder_ids.edit(1) as line,
        ):
            line.pan_assigned_employee_ids.remove(self.ann.id)
        self.assertEqual(self.paint.pan_assigned_employee_ids, self.bob)

    def test_filters(self):
        self._assign(self.saw, self.ann)
        Workorder = self.env["mrp.workorder"].with_user(self.operator)
        mine = [("pan_assigned_employee_ids.user_id", "=", self.operator.id)]
        self.assertEqual(Workorder.search(mine), self.saw)
        found = Workorder.search([("pan_assigned_employee_ids", "ilike", "Ann")])
        self.assertEqual(found, self.saw)
        groups = Workorder.formatted_read_group(
            [("production_id", "=", self.order.id)],
            ["pan_assigned_employee_ids"],
            ["__count"],
        )
        self.assertEqual(len(groups), 2)

    def test_my_work(self):
        """Over all work centers, what runs first; not what is done or of somebody else."""
        self.company.pan_shop_floor_sign_in = True
        other = self._order()
        self._assign(self.saw, self.ann)
        self._assign(other.workorder_ids[0], self.ann | self.bob)
        self._assign(self.paint, self.bob)
        ann, bob = self._pass("BADGE1"), self._pass("BADGE2")
        self.ok(other.workorder_ids[0], "start", operator=bob)
        mine = self.floor().home(ann)["mine"]
        self.assertEqual(
            [card["id"] for card in mine], [other.workorder_ids[0].id, self.saw.id]
        )
        self.assertEqual(mine[1]["workcenter"], "Saw")
        self.assertEqual(mine[1]["assigned"], ["Ann"])
        self.assertEqual(self.floor().home()["mine"], [])
        self.ok(self.saw, "done", operator=ann, qty=5, seen=0)
        mine = self.floor().home(ann)["mine"]
        self.assertNotIn(self.saw.id, [card["id"] for card in mine])
        # The last one is there until the order is closed.
        self.ok(self.paint, "done", operator=bob, qty=5, seen=0)
        cards = {card["id"]: card for card in self.floor().home(bob)["mine"]}
        self.assertEqual(cards[self.paint.id]["state"], "close")

    def test_my_work_without_sign_in(self):
        self._assign(self.saw, self.ann)
        self.assertEqual([c["id"] for c in self.floor().home()["mine"]], [self.saw.id])
        self.assertEqual(self.floor(self.operator_2).home()["mine"], [])

    def test_mine_in_the_list(self):
        """It is there, however long the list."""
        self._assign(self.saw, self.ann)
        self._order()
        self.order.date_start = "2099-01-01"
        limit = "odoo.addons.pan_shop_floor.models.shop_floor.LIMIT"
        with patch(limit, 1):
            cards = self.floor().orders(self.saw_center.id)["orders"]
            others = self.floor(self.operator_2).orders(self.saw_center.id)["orders"]
        self.assertIn((self.saw.id, True), [(c["id"], c["mine"]) for c in cards])
        self.assertNotIn(True, [card["mine"] for card in others])

    def test_not_allowed(self):
        self.saw_center.pan_employee_ids = self.bob
        message = "Ann cannot work at Saw."
        with self.assertRaisesRegex(ValidationError, message):
            self._assign(self.saw, self.ann | self.bob)
        self._assign(self.saw, self.bob)
        # Who is not assigned can work here all the same; who is not allowed cannot.
        self.assertEqual(self.refused("not_allowed", self.saw, "start"), message)
        self.saw_center.pan_employee_ids = False
        self.ok(self.saw, "start")

    def test_other_work_center(self):
        """Who cannot work at the new one is not assigned any more, and the order says so."""
        self.paint_center.pan_employee_ids = self.bob
        self._assign(self.saw, self.ann | self.bob)
        self.saw.with_user(self.boss).workcenter_id = self.paint_center
        self.assertEqual(self.saw.pan_assigned_employee_ids, self.bob)
        self.assertIn(
            "Ann cannot work at Paint. Not assigned to Sawing any more.",
            self.order.message_ids[0].body,
        )

    def test_operators_of_the_work_center_change(self):
        self._assign(self.saw, self.ann)
        done = self._order().workorder_ids[0]
        self._assign(done, self.ann)
        self.ok(done, "done", qty=5, seen=0)
        self.saw_center.with_user(self.boss).pan_employee_ids = self.bob
        self.assertFalse(self.saw.pan_assigned_employee_ids)
        self.assertEqual(done.pan_assigned_employee_ids, self.ann)

    def test_other_company(self):
        company = self.env["res.company"].create({"name": "Other"})
        other = self.env["hr.employee"].create(
            {"name": "Cor", "company_id": company.id}
        )
        with self.assertRaises(ValidationError):
            self.saw.pan_assigned_employee_ids = other

    def test_backorder_and_duplicate(self):
        self._assign(self.order.workorder_ids, self.ann)
        self.assertFalse(self.order.copy().workorder_ids.pan_assigned_employee_ids)
        backorder = self.order._split_productions({self.order: [2, 3]})[1]
        self.assertEqual(backorder.workorder_ids.pan_assigned_employee_ids, self.ann)
        self.assertEqual(self.order.workorder_ids.pan_assigned_employee_ids, self.ann)
