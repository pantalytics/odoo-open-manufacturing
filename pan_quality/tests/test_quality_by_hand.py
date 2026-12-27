# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.exceptions import AccessError, UserError
from odoo.tests import Form, tagged

from .common import QualityCommon


@tagged("post_install", "-at_install")
class TestByHand(QualityCommon):
    """A check that the warehouse asks for itself, from the transfer."""

    def _form(self, document, user=None):
        document = document.with_user(user or self.worker)
        return Form.from_action(document.env, document.action_pan_create_check())

    def _create(self, form):
        action = form.save().action_create()
        self.assertEqual(action["res_model"], "pan.quality.check.wizard")
        dialog = Form.from_action(self.env(user=self.worker), action)
        self.assertFalse(dialog.has_worksheet)
        return self.env["pan.quality.check"].browse(
            action["context"]["default_check_ids"]
        )

    def test_filled_in(self):
        picking = self._receipt()
        form = self._form(picking)
        self.assertEqual(form.picking_id, picking)
        self.assertEqual(form.product_id, self.product)
        self.assertEqual(
            form.team_id, self.env["pan.quality.team"]._usual(self.company)
        )
        form.title = "Weight"
        form.test_type = "measure"
        form.norm = 10
        self.assertEqual((form.tolerance_min, form.tolerance_max), (10, 10))
        form.tolerance_max = 12
        form.note = "<p>On the scale</p>"
        form.reason = "<p>Asked by phone</p>"
        check = self._create(form)
        self.assertRecordValues(
            check,
            [
                {
                    "picking_id": picking.id,
                    "product_id": self.product.id,
                    "company_id": self.company.id,
                    "title": "Weight",
                    "tolerance_min": 10,
                    "tolerance_max": 12,
                    "is_manual": True,
                    "state": "none",
                    "create_uid": self.worker.id,
                }
            ],
        )
        self.assertIn("On the scale", check.with_user(self.worker).note)
        self.assertIn("Asked by phone", check.reason)
        action = picking.button_validate()
        self.assertEqual(self._wizard(action).check_id, check, "it holds it back")
        check.with_user(self.worker)._answer(measure=11)
        picking.button_validate()
        self.assertEqual(picking.state, "done")

    def test_more_products(self):
        picking = self._receipt([(self.product, 1), (self.other, 1)])
        form = self._form(picking)
        self.assertFalse(form.product_id)
        self.assertEqual(set(form.product_ids), set(self.product | self.other))
        form.title = "Look"
        self.assertFalse(self._create(form).product_id, "of the transfer as a whole")

    def test_only_through_here(self):
        """No right to make checks in another way, and nothing in this way that is not of this transfer."""
        picking = self._receipt([(self.serial, 2)])
        with self.assertRaises(AccessError):
            picking.pan_check_ids.create({"title": "x", "picking_id": picking.id})
        lot = picking.move_ids.move_line_ids
        lot.lot_name = "L1"
        wizard = self.env["pan.quality.new.wizard"].with_user(self.worker)
        vals = {"picking_id": picking.id, "title": "x"}
        for wrong in (
            {"product_id": self.other.id},
            {"product_id": self.serial.id, "lot_name": "L2"},
            {"lot_name": "L1"},
            {"test_type": "worksheet"},
            {"title": " "},
        ):
            with self.assertRaises(UserError):
                wizard.create({**vals, **wrong}).action_create()
        good = {"product_id": self.serial.id, "lot_name": "L1"}
        wizard.create({**vals, **good}).action_create()
        self.assertEqual(picking.pan_check_ids.lot_name, "L1")
        with self.assertRaises(UserError):
            wizard.create({"title": "x"}).action_create()
        self.assertEqual(len(picking.pan_check_ids), 1)

    def test_other_company(self):
        company = self.env["res.company"].create({"name": "Other"})
        receipts = self.env["stock.picking.type"].search(
            [("company_id", "=", company.id), ("code", "=", "incoming")], limit=1
        )
        secret = self.env["stock.picking"].create({"picking_type_id": receipts.id})
        wizard = self.env["pan.quality.new.wizard"].with_user(self.worker)
        with self.assertRaises(AccessError):
            wizard.create({"picking_id": secret.id, "title": "x"})
        with self.assertRaises(AccessError):
            secret.with_user(self.worker).action_pan_create_check()
        team = self.env["pan.quality.team"].create(
            {"name": "x", "company_id": company.id}
        )
        with self.assertRaises(AccessError):
            wizard.create(
                {"picking_id": self._receipt().id, "title": "x", "team_id": team.id}
            )

    def test_closed(self):
        picking = self._receipt()
        wizard = self.env["pan.quality.new.wizard"].with_user(self.worker)
        wizard = wizard.create({"picking_id": picking.id, "title": "x"})
        picking.button_validate()
        with self.assertRaisesRegex(UserError, "closed already"):
            wizard.action_create()
        with self.assertRaisesRegex(UserError, "closed already"):
            picking.action_pan_create_check()

    def test_on_demand(self):
        """The control points that wait for somebody to ask, and only those that fit."""
        point = self._point(
            frequency="on_demand", measure_on="line", product_ids=[(5, 0, 0)]
        )
        other = self._point(frequency="on_demand", product_ids=[(6, 0, self.other.ids)])
        self._point(title="Always", product_ids=[(6, 0, self.other.ids)])
        picking = self._receipt([(self.product, 1), (self.serial, 2)])
        self.assertFalse(picking.pan_check_ids)
        line = picking.move_ids[1].move_line_ids
        line.write({"lot_name": "L1", "quantity": 1})
        line.copy({"lot_name": "L2", "quantity": 1})
        form = self._form(picking)
        self.assertEqual(list(form.point_ids), [point])
        form.point_id = point
        form.product_id = self.serial
        checks = self._create(form)
        self.assertEqual(sorted(checks.mapped("lot_name")), ["L1", "L2"])
        self.assertEqual(checks.point_id, point)
        self.assertTrue(all(checks.mapped("is_manual")))
        picking.action_pan_quality_checks()
        self.assertEqual(picking.pan_check_ids, checks, "they stay")
        wizard = self.env["pan.quality.new.wizard"].with_user(self.worker)
        with self.assertRaisesRegex(UserError, "nothing to check"):
            wizard.create(
                {"picking_id": picking.id, "point_id": other.id}
            ).action_create()

    def test_backorder(self):
        """What comes later is still to be checked then."""
        picking = self._receipt([(self.product, 5), (self.other, 5)])
        form = self._form(picking)
        form.title = "Look"
        form.product_id = self.other
        check = self._create(form)
        picking.move_ids.filtered(lambda m: m.product_id == self.other).quantity = 0
        picking.with_context(skip_backorder=True).button_validate()
        self.assertEqual(picking.state, "done")
        backorder = self.env["stock.picking"].search(
            [("backorder_id", "=", picking.id)]
        )
        self.assertEqual(check.exists().picking_id, backorder)

    def test_own_instructions(self):
        """Of a check by hand they can be typed, until it is answered. Of a control point they are read there."""
        model = self.env["pan.quality.check"].with_user(self.quality_user)
        check = model.create({"title": "x", "note": "<p>One</p>"})
        self.assertIn("One", check.note)
        check.note = "<p>Two</p>"
        self.assertIn("Two", check.note)
        check.action_pass()
        with self.assertRaisesRegex(UserError, "Only an open check"):
            check.note = "<p>Three</p>"
        check.reason = "<p>Later</p>"
        self.assertIn("Later", check.reason)
        point = self._point(note="<p>Point</p>")
        check = model.create({"title": "x", "point_id": point.id, "note": "<p>x</p>"})
        self.assertIn("Point", check.note)
        with self.assertRaisesRegex(UserError, "Only an open check"):
            check.note = "<p>Two</p>"
        point.note = "<p>New</p>"
        self.assertIn("New", check.note)

    def test_date_assigned(self):
        alert = self.env["pan.quality.alert"].with_user(self.quality_user)
        alert = alert.create({"title": "x"})
        self.assertFalse(alert.date_assign)
        alert.user_id = self.quality_user
        self.assertTrue(alert.date_assign)
        with Form(alert) as form:
            form.date_assign = "2026-01-02 03:04:05"
        alert.user_id = self.manager
        self.assertEqual(str(alert.date_assign), "2026-01-02 03:04:05")
