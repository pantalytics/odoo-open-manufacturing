# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from datetime import timedelta

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import freeze_time, tagged

from .common import PlmCommon


@tagged("post_install", "-at_install")
class TestApply(PlmCommon):
    def _ready(self, **vals):
        change = self._change(**vals)
        change.stage_id = self.ready
        return change

    def _cron(self, days):
        with freeze_time(fields.Datetime.now() + timedelta(days=days)):
            self.env["pan.plm.change"]._cron_apply()

    def test_apply(self):
        order = self.env["mrp.production"].create({"product_id": self.table.id})
        order.action_confirm()
        rule = self.env["stock.warehouse.orderpoint"].create(
            {"product_id": self.table.id, "bom_id": self.bom.id}
        )
        change = self._ready()
        new = change.new_bom_id
        self._line(new, self.wood).product_qty = 5
        change.action_apply()
        self.assertEqual((self.bom.active, new.active), (False, True))
        self.assertEqual((change.state, change.stage_id), ("done", self.final))
        self.assertEqual(order.bom_id, self.bom)
        self.assertEqual(self._line(self.bom, self.wood).operation_id.name, "Cut")
        self.assertEqual(rule.bom_id, new)
        later = self.env["mrp.production"].create({"product_id": self.table.id})
        self.assertEqual(later.bom_id, new)
        self.assertEqual(
            later.move_raw_ids.filtered(
                lambda m: m.product_id == self.wood
            ).product_uom_qty,
            5,
        )
        # What changed stays as it was applied.
        self._line(new.sudo(), self.wood).product_qty = 9
        self.assertEqual(change.line_ids.new_value, "5")
        with self.assertRaises(UserError):
            change.stage_id = self.new

    def test_wrong_stage(self):
        change = self._change()
        with self.assertRaisesRegex(UserError, "not applied in the stage"):
            change.action_apply()

    def test_on_a_date(self):
        change = self._ready(
            effectivity="date",
            effectivity_date=fields.Datetime.now() + timedelta(days=3),
        )
        change.action_apply()
        self.assertEqual(change.state, "scheduled")
        self._cron(1)
        self.assertTrue(self.bom.active)
        self._cron(4)
        self.assertEqual(change.state, "done")
        self.assertTrue(change.new_bom_id.active)

    def test_date_moved(self):
        change = self._ready(
            effectivity="date",
            effectivity_date=fields.Datetime.now() + timedelta(days=3),
        )
        change.action_apply()
        change.effectivity_date = fields.Datetime.now() + timedelta(days=9)
        self.assertEqual(change.state, "progress")

    def test_date_comes_and_it_was_changed(self):
        change = self._ready(
            effectivity="date",
            effectivity_date=fields.Datetime.now() + timedelta(days=3),
        )
        change.action_apply()
        self._line(self.bom, self.screw).product_qty = 12
        self._cron(4)
        self.assertEqual(change.state, "progress")
        self.assertTrue(self.bom.active)
        self.assertEqual(change.activity_ids.user_id, self.engineer)
        self.assertIn("in the meantime", change.activity_ids.note)

    def test_current_version_was_changed(self):
        change = self._ready()
        self._line(change.new_bom_id, self.wood).product_qty = 5
        self._line(self.bom, self.screw).product_qty = 12
        self.assertTrue(change.has_conflict)
        with self.assertRaisesRegex(UserError, "in the meantime"):
            change.action_apply()
        self.assertEqual(
            self._rows(change.conflict_line_ids),
            {("component", "update", "Screw", "product_qty")},
        )
        change.action_up_to_date()
        self.assertFalse(change.has_conflict)
        # Nothing is merged: that it goes back from 12 to 8 is now in what changed.
        self.assertEqual(
            {(x.name, x.old_value, x.new_value) for x in change.line_ids},
            {("Wood", "4", "5"), ("Screw", "12", "8")},
        )

    def test_two_changes(self):
        one, two = self._ready(), self._ready()
        self._line(one.new_bom_id, self.wood).product_qty = 5
        one.new_bom_id.bom_line_ids = [
            (0, 0, {"product_id": self.glue.id, "product_qty": 1})
        ]
        self._line(two.new_bom_id, self.screw).product_qty = 9
        one.action_apply()
        self.assertTrue(two.has_conflict)
        with self.assertRaisesRegex(UserError, "in the meantime"):
            two.action_apply()
        two.action_up_to_date()
        self.assertEqual(two.bom_id, one.new_bom_id)
        self.assertEqual(two.version, 3)
        self.assertEqual(
            self._rows(two.line_ids),
            {
                ("component", "update", "Wood", "product_qty"),
                ("component", "update", "Screw", "product_qty"),
                ("component", "remove", "Glue", ""),
            },
        )
        two.action_apply()
        self.assertEqual(
            (self.bom | one.new_bom_id | two.new_bom_id).filtered("active"),
            two.new_bom_id,
        )

    def test_approval_after_up_to_date(self):
        """Approved against another version: that is not what is applied."""
        self._role(self.review, self.approver)
        change = self._change()
        change.stage_id = self.review
        self._answer(change, self.approver)
        change.stage_id = self.ready
        self._line(self.bom, self.screw).product_qty = 12
        change.action_up_to_date()
        with self.assertRaisesRegex(UserError, "approval of"):
            change.action_apply()
