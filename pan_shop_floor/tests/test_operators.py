# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import time
from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import AccessError, UserError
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

    def _wrong(self, employee, times, user=None):
        for _i in range(times):
            self.assertIn(
                "Wrong",
                self.floor(user).sign_in(employee_id=employee.id, pin="0")["message"],
            )

    def _at(self, minutes):
        later = fields.Datetime.now() + timedelta(minutes=minutes)
        return patch.object(fields.Datetime, "now", lambda *a: later)

    def test_guessing_a_pin(self):
        floor, other = self.floor(), self.floor(self.operator_2)
        bob = {"employee_id": self.bob.id, "pin": "1234"}
        self._wrong(self.bob, 3)
        self._wrong(self.bob, 2, self.operator_2)
        for tablet in (floor, other):
            self.assertIn("Too many", tablet.sign_in(**bob)["message"])
        # His badge is no guess, and neither is somebody else's PIN.
        self.cas.pin = "5678"
        self.assertTrue(floor.sign_in(employee_id=self.cas.id, pin="5678")["ok"])
        self.assertIn("Too many", floor.sign_in(**bob)["message"])
        with self._at(1.1):
            self._wrong(self.bob, 1)
            self.assertEqual(floor.sign_in(**bob)["wait"], 2, "twice as long")
        with self._at(4):
            self.assertTrue(floor.sign_in(**bob)["ok"])
            self._wrong(self.bob, 4)

    def test_signing_in_yourself_gives_no_new_guesses(self):
        for _round in range(2):
            self._wrong(self.bob, 2)
            self.assertTrue(self.floor().sign_in(badge="BADGE1")["ok"])
        self._wrong(self.bob, 1)
        answer = self.floor().sign_in(employee_id=self.bob.id, pin="1234")
        self.assertIn("Too many", answer["message"])

    def test_guessing_at_everybody(self):
        people = self.env["hr.employee"].create(
            [{"name": f"P{i}", "pin": "9999"} for i in range(5)]
        )
        for person in people:
            self._wrong(person, 2)
        answer = self.floor().sign_in(employee_id=self.bob.id, pin="1234")
        self.assertIn("Too many", answer["message"], "the tablet waits")
        other = self.floor(self.operator_2)
        self.assertTrue(other.sign_in(employee_id=self.bob.id, pin="1234")["ok"])

    def test_a_pass_ends(self):
        workorder = self._order().workorder_ids[0]
        module = "odoo.addons.pan_shop_floor.models.shop_floor_op.time.time"

        def sign_in():
            return self.floor().sign_in(employee_id=self.bob.id, pin=self.bob.pin)[
                "pass"
            ]

        for name, end in (
            ("sign out", lambda bob: self.floor().sign_out(bob)),
            ("PIN", lambda bob: self.bob.write({"pin": "4321"})),
            ("badge", lambda bob: self.bob.write({"barcode": "BADGE2"})),
        ):
            with self.subTest(name):
                bob = sign_in()
                self.bob.write({"pin": self.bob.pin, "name": "Bob"})
                self.assertFalse(self.floor().home(bob)["signed_out"])
                now = time.time()
                with patch(module, lambda now=now: now - 60):
                    end(bob)
                self.assertTrue(self.floor().home(bob)["signed_out"])
                self.refused("operator", workorder, "start", operator=bob)
                self.ok(workorder, "start", operator=bob, age=120)
                self.ok(workorder, "pause", operator=bob, age=110)

    def test_first_pin_at_the_tablet(self):
        with self.assertRaises(AccessError):
            self.floor().set_pin(self.cas.id, "2468")
        boss = self.floor(self.boss)
        self.assertFalse(boss.set_pin(self.cas.id, "12")["ok"])
        self.assertTrue(boss.set_pin(self.cas.id, "2468")["ok"])
        self.assertEqual(self.cas.pin, "2468")
        self.assertFalse(boss.set_pin(self.cas.id, "1357")["ok"], "it has one")

    def test_the_company_of_the_work_order(self):
        """Which company is ticked first in Odoo does not decide whether somebody has to sign in."""
        workorder = self._order().workorder_ids[0]
        other = self.env["res.company"].create({"name": "Other"})
        self.operator.company_ids |= other
        floor = self.floor().with_context(
            allowed_company_ids=[other.id, self.company.id]
        )
        tap = {"kind": "start", "workorder": workorder.id}
        answer = floor.run([{**tap, "uid": "a"}])
        self.assertEqual(answer["results"][0]["code"], "operator")
        self.assertTrue(answer["workorders"][0]["sign_in"])
        self.assertTrue(floor.orders(self.saw_center.id)["sign_in"])
        self.assertTrue(floor.home()["sign_in"])
        self.assertIn("Bob", [one["name"] for one in floor.operators()])
        bob = floor.sign_in(employee_id=self.bob.id, pin="1234")["pass"]
        answer = floor.run([{**tap, "uid": "b", "operator": bob}])
        self.assertTrue(answer["results"][0]["ok"], answer)
        # And the other way round: no sign in where the company does not ask it.
        self.company.pan_shop_floor_sign_in = False
        other.pan_shop_floor_sign_in = True
        answer = floor.run([{**tap, "uid": "c"}])
        self.assertTrue(answer["results"][0]["ok"], answer)

    def test_one_operator_at_two_tablets(self):
        workorder = self._order().workorder_ids[0]
        here = self.floor().sign_in(badge="BADGE1")["pass"]
        there = self.floor(self.operator_2).sign_in(badge="BADGE1")["pass"]
        self.ok(workorder, "start", operator=here)
        self.ok(workorder, "start", operator=there, user=self.operator_2)
        self.assertTrue(self.last["workorders"][0]["mine"])
        self.assertEqual(len(workorder.time_ids), 1, "one person")
        self.ok(workorder, "pause", operator=there, user=self.operator_2)
        self.assertTrue(workorder.time_ids.date_end)

    def test_pause_somebody_else(self):
        workorder = self._order().workorder_ids[0]
        ann = self.floor().sign_in(badge="BADGE1")["pass"]
        bob = self.floor().sign_in(employee_id=self.bob.id, pin="1234")["pass"]
        self.ok(workorder, "start", operator=ann)
        self.assertEqual(self.floor().clocks(ann)[0]["id"], workorder.id)
        self.assertFalse(self.floor().clocks(bob))
        self.ok(workorder, "start", operator=bob)
        running = self.last["workorders"][0]["running"]
        self.assertEqual({one["name"] for one in running}, {"Ann", "Bob"})
        whose = next(one for one in running if one["name"] == "Ann")
        self.ok(workorder, "pause", operator=bob, whose=whose)
        still = workorder.time_ids.filtered(lambda t: not t.date_end)
        self.assertEqual(still.pan_employee_id, self.bob)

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
        self.floor().sign_in(employee_id=self.bob.id, pin="1234")
        other = self.env["pan.shop.floor.pass"].search([], order="id desc", limit=1)
        number, until, sign = real.split(".")
        for wrong in (
            f"{other.id}.{until}.{sign}",
            f"{number}.{int(until) + 1}.{sign}",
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

    def test_the_only_allowed_operator_left(self):
        """The work center stays closed, and the screen says what a manager can do."""
        self.saw_center.pan_employee_ids = self.bob
        workorder = self._order().workorder_ids[0]
        self.bob.active = False
        ann = self.floor().sign_in(badge="BADGE1")["pass"]
        text = self.refused("not_allowed", workorder, "start", operator=ann)
        self.assertIn("archived", text)
        names = [e["name"] for e in self.floor().operators(self.saw_center.id)]
        self.assertIn("Ann", names)
        self.assertNotIn("Bob", names)
        # A manager sees who it was, and changes it.
        center = self.saw_center.with_user(self.boss)
        shown = center.web_read({"pan_employee_ids": {"fields": {"display_name": {}}}})
        self.assertEqual(shown[0]["pan_employee_ids"][0]["display_name"], "Bob")
        center.pan_employee_ids = [(3, self.bob.id), (4, self.ann.id)]
        self.ok(workorder, "start", operator=ann)

    def test_the_only_allowed_operator_deleted(self):
        self.saw_center.pan_employee_ids = self.bob
        with self.assertRaisesRegex(UserError, "Saw"):
            self.bob.unlink()
        self.saw_center.pan_employee_ids = self.ann | self.bob
        self.bob.unlink()
        self.assertEqual(self.saw_center.pan_employee_ids, self.ann)

    def test_allowed_work_center(self):
        self.saw_center.pan_employee_ids = self.bob
        workorder = self._order().workorder_ids[0]
        ann = self.floor().sign_in(badge="BADGE1")["pass"]
        bob = self.floor().sign_in(employee_id=self.bob.id, pin="1234")["pass"]
        self.refused("not_allowed", workorder, "start", operator=ann)
        self.ok(workorder, "start", operator=bob)
        # The screen says so before anybody taps; as long as nobody signed in, that is what comes first.
        said = [
            self.floor().workorder(workorder.id, who)["not_allowed"]
            for who in (ann, bob, None)
        ]
        self.assertEqual(said, [f"Ann cannot work at {self.saw_center.name}.", "", ""])
        names = [e["name"] for e in self.floor().operators(self.saw_center.id)]
        self.assertEqual(names, ["Bob"])
        center = next(
            c
            for c in self.floor().home(ann)["workcenters"]
            if c["id"] == self.saw_center.id
        )
        self.assertFalse(center["allowed"])
