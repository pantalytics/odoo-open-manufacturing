# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.tests import tagged

from .common import ShopFloorCommon


@tagged("post_install", "-at_install")
class TestOperators(ShopFloorCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company.pan_shop_floor_sign_in = True
        cls.ann, cls.bob, cls.cas = cls.env["hr.employee"].create(
            [
                {"name": "Ann", "barcode": "BADGE1", "company_id": cls.company.id},
                {"name": "Bob", "pin": "1234", "company_id": cls.company.id},
                {"name": "Cas", "company_id": cls.company.id},
            ]
        )

    def test_badge_and_pin(self):
        floor = self.floor()
        ann = floor.sign_in(badge="BADGE1")
        self.assertEqual(ann["operator"]["name"], "Ann")
        self.assertFalse(floor.sign_in(employee_id=self.bob.id, pin="1111")["ok"])
        self.assertTrue(floor.sign_in(employee_id=self.bob.id, pin="1234")["ok"])
        for pin in ("", None, False):
            self.assertFalse(floor.sign_in(employee_id=self.cas.id, pin=pin)["ok"])
        self.assertFalse(floor.sign_in(badge="")["ok"])

    def test_wait_after_five(self):
        floor = self.floor()
        for _i in range(5):
            self.assertIn(
                "Wrong", floor.sign_in(employee_id=self.bob.id, pin="0")["message"]
            )
        right = floor.sign_in(employee_id=self.bob.id, pin="1234")
        self.assertIn("Too many", right["message"])
        other = self.floor(self.operator_2)
        self.assertTrue(other.sign_in(employee_id=self.bob.id, pin="1234")["ok"])
        later = fields.Datetime.now() + timedelta(seconds=61)
        with patch.object(fields.Datetime, "now", lambda *a: later):
            self.assertTrue(floor.sign_in(employee_id=self.bob.id, pin="1234")["ok"])

    def test_two_at_one_tablet(self):
        workorder = self._order().workorder_ids[0]
        ann = self.floor().sign_in(badge="BADGE1")["pass"]
        bob = self.floor().sign_in(employee_id=self.bob.id, pin="1234")["pass"]
        self.refused("operator", workorder, "start")
        self.ok(workorder, "start", operator=ann)
        self.assertTrue(self.last["workorders"][0]["mine"])
        self.ok(workorder, "start", operator=bob)
        self.ok(workorder, "start", operator=bob)
        self.assertEqual(
            workorder.time_ids.pan_employee_id, self.ann | self.bob, "one each"
        )
        self.assertEqual(len(workorder.time_ids), 2)
        self.ok(workorder, "pause", operator=ann)
        times = workorder.time_ids
        self.assertTrue(
            times.filtered(lambda t: t.pan_employee_id == self.ann).date_end
        )
        self.assertFalse(
            times.filtered(lambda t: t.pan_employee_id == self.bob).date_end
        )

    def test_a_pass_is_not_made_up(self):
        workorder = self._order().workorder_ids[0]
        real = self.floor().sign_in(badge="BADGE1")["pass"]
        employee, until, sign = real.split(".")
        for wrong in (
            f"{self.bob.id}.{until}.{sign}",
            f"{employee}.{int(until) + 1}.{sign}",
            "1",
            "a.b.c",
            5,
        ):
            self.refused("operator", workorder, "start", operator=wrong)
        # A pass is of the tablet it was given to.
        self.refused(
            "operator", workorder, "start", operator=real, user=self.operator_2
        )

    def test_pass_of_an_employee_who_left(self):
        workorder = self._order().workorder_ids[0]
        ann = self.floor().sign_in(badge="BADGE1")["pass"]
        self.ann.active = False
        self.refused("operator", workorder, "start", operator=ann)

    def test_pass_that_ran_out(self):
        workorder = self._order().workorder_ids[0]
        ann = self.floor().sign_in(badge="BADGE1")["pass"]
        module = "odoo.addons.pan_shop_floor.models.shop_floor_sign_in.time.time"
        later = float(ann.split(".")[1]) + 60
        with patch(module, lambda: later):
            self.refused("operator", workorder, "start", operator=ann)
            self.ok(workorder, "start", operator=ann, age=120)

    def test_allowed_work_center(self):
        self.saw_center.pan_employee_ids = self.bob
        workorder = self._order().workorder_ids[0]
        ann = self.floor().sign_in(badge="BADGE1")["pass"]
        bob = self.floor().sign_in(employee_id=self.bob.id, pin="1234")["pass"]
        self.refused("operator", workorder, "start", operator=ann)
        self.ok(workorder, "start", operator=bob)
        names = [e["name"] for e in self.floor().operators(self.saw_center.id)]
        self.assertEqual(names, ["Bob"])
        center = next(
            c
            for c in self.floor().home(ann)["workcenters"]
            if c["id"] == self.saw_center.id
        )
        self.assertFalse(center["allowed"])
