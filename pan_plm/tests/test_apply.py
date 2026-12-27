# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from datetime import timedelta
from unittest.mock import patch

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

    def _undoes(self, change):
        action = change.action_up_to_date()
        self.assertEqual(action["res_model"], "pan.plm.update.wizard")
        model = self.env["pan.plm.update.wizard"].with_user(self.engineer)
        return model.browse(action["res_id"])

    def test_what_a_colleague_did(self):
        """Per line whose it is: a value, a part that came with its operation, and one that went."""
        change = self._ready()
        new = change.new_bom_id
        self._line(new, self.wood).product_qty = 5
        glueing = self.env["mrp.routing.workcenter"].create(
            {"name": "Glue", "workcenter_id": self.saw.id, "bom_id": self.bom.id}
        )
        self.bom.bom_line_ids = [
            (
                0,
                0,
                {
                    "product_id": self.glue.id,
                    "product_qty": 3,
                    "operation_id": glueing.id,
                },
            )
        ]
        self._line(self.bom, self.wood).product_qty = 6
        self.bom.operation_ids[1].time_cycle_manual = 20
        self._line(self.bom, self.screw).unlink()
        wizard = self._undoes(change)
        self.assertEqual(
            {(x.name, x.action) for x in wizard.line_ids},
            {
                ("Wood", "update"),
                ("Drill", "update"),
                ("Glue", "add"),
                ("Screw", "remove"),
            },
        )
        for line in wizard.line_ids:
            line.use = "mine" if line.name == "Wood" else "theirs"
        self.bom.product_qty = 2
        with self.assertRaisesRegex(UserError, "Look at it again"):
            wizard.action_confirm()
        self.bom.product_qty = 1
        wizard.action_confirm()
        self.assertFalse(change.has_conflict)
        self.assertEqual(
            {(x.name, x.old_value, x.new_value) for x in change.line_ids},
            {("Wood", "6", "5")},
        )
        glue = self._line(new, self.glue)
        self.assertEqual((glue.product_qty, glue.operation_id.name), (3, "Glue"))
        self.assertEqual(glue.operation_id.bom_id, new)
        self.assertFalse(self._line(new, self.screw))
        change.action_apply()
        self.assertTrue(new.active)

    def test_both_did_the_same(self):
        change = self._ready()
        for bom in (self.bom, change.new_bom_id):
            self._line(bom, self.screw).product_qty = 12
        self.assertTrue(change.has_conflict)
        self.assertIs(change.action_up_to_date(), True, "nothing is undone")
        self.assertFalse(change.has_conflict)

    def test_the_default_stays_the_default(self):
        """A new version of an alternative does not become what Odoo makes by default, nor the other way round."""
        for sequences in ((False, False), (5, 5), (1, 2)):
            for which in (0, 1):
                with self.subTest(sequences=sequences, which=which):
                    self.env["mrp.bom"].search(
                        [("product_tmpl_id", "=", self.table.product_tmpl_id.id)]
                    ).active = False
                    boms = [
                        self.bom.copy({"code": c, "active": True}) for c in ("A", "B")
                    ]
                    for bom, sequence in zip(boms, sequences, strict=True):
                        self.env.cr.execute(
                            "UPDATE mrp_bom SET sequence = %s WHERE id = %s",
                            [sequence or None, bom.id],
                        )
                    self.env.invalidate_all()
                    change = self._ready(bom_id=boms[which].id)
                    change.action_apply()
                    found = self.env["mrp.bom"]._bom_find(self.table)[self.table]
                    self.assertEqual(found.code, "A")

    def test_a_kit_that_is_sold(self):
        """Odoo refuses another version of a kit in open sales orders: said when the work starts, not at the end."""
        self.bom.type = "phantom"

        def held(bom):
            raise UserError("As long as there are some sale order lines ...")

        with patch.object(type(self.bom), "_ensure_bom_is_free", held, create=True):
            change = self._ready()
            self.assertIn("open sales orders", change.held_by)
            told = "".join(change.message_ids.mapped("body"))
            self.assertIn("open sales orders", told)
            with self.assertRaisesRegex(UserError, "delivered and invoiced"):
                change.action_apply()
        self.assertTrue(self.bom.active)

    def test_a_kit_that_is_really_sold(self):
        """Only with sale_mrp: the run `all` of tools/ci_test.sh has it."""
        if "sale.order" not in self.env:
            return
        self.bom.write({"type": "phantom", "operation_ids": [(5, 0, 0)]})
        sale = self.env["sale.order"].create(
            {
                "partner_id": self.env["res.partner"].create({"name": "Buyer"}).id,
                "order_line": [(0, 0, {"product_id": self.table.id})],
            }
        )
        change = self._ready()
        self.assertFalse(change.held_by)
        sale.action_confirm()
        change.invalidate_recordset()
        self.assertIn("open sales orders", change.held_by)
        with self.assertRaisesRegex(UserError, "delivered and invoiced"):
            change.action_apply()
        sale.picking_ids.action_cancel()
        change.action_apply()
        self.assertTrue(change.new_bom_id.active)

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
        wizard = self._undoes(change)
        self.assertEqual(
            [(x.name, x.theirs, x.mine) for x in wizard.line_ids],
            [("Screw", "12", "8")],
        )
        with self.assertRaisesRegex(UserError, "every line"):
            wizard.action_confirm()
        self.assertTrue(change.has_conflict)
        wizard.action_mine()
        self.assertFalse(change.has_conflict)
        self.assertIn("Screw Quantity: 12 → 8", change.message_ids[0].body)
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
        self._undoes(two).action_mine()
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
        self._undoes(change).action_theirs()
        with self.assertRaisesRegex(UserError, "approval of"):
            change.action_apply()

    def _scheduled(self, **vals):
        change = self._ready(
            effectivity="date",
            effectivity_date=fields.Datetime.now() + timedelta(days=3),
            **vals,
        )
        change.action_apply()
        return change

    def _told(self, change):
        """Whom the planned action tells that it could not be applied."""
        self._line(self.bom, self.screw).product_qty += 1
        self._cron(4)
        self.assertEqual(change.state, "progress")
        return change.activity_ids.user_id

    def test_who_is_told(self):
        """Somebody who is there and can do something about it."""
        admins = self.env.ref("pan_plm.group_manager").all_user_ids
        change = self._scheduled(user_id=False)
        self.assertEqual(self._told(change), self.engineer, "who made it")
        change = self._scheduled()
        self.engineer.group_ids = self.env.ref("mrp.group_mrp_user")
        told = self._told(change)
        self.assertTrue(told)
        self.assertEqual(told, admins.filtered("active"))
        self._role(self.ready, self.approver, is_required=False)
        change = self._scheduled(user=self.approver, user_id=self.operator.id)
        change.sudo().write({"create_uid": self.operator.id})
        self.env.cr.execute(
            "UPDATE pan_plm_change SET create_uid = %s WHERE id = %s",
            [self.operator.id, change.id],
        )
        change.invalidate_recordset()
        self.assertEqual(self._told(change), self.approver)

    def test_responsible_who_left(self):
        change = self._scheduled(user=self.approver, user_id=self.engineer.id)
        self.engineer.active = False
        self.assertEqual(self._told(change), self.approver)

    def test_archived(self):
        change = self._change()
        change.stage_id = self.ready
        change.action_archive()
        with self.assertRaisesRegex(UserError, "archived"):
            change.action_apply()
        self.assertTrue(self.bom.active)
        change.action_unarchive()
        change.action_apply()
        self.assertEqual(change.state, "done")

    def test_archived_and_scheduled(self):
        change = self._scheduled()
        for archive in (change.action_archive, change.sudo().action_archive):
            with self.assertRaisesRegex(UserError, "Cancel it first"):
                archive()
        self.assertTrue(change.active)
        change.action_cancel()
        change.action_archive()
        change.action_reopen()
        with self.assertRaisesRegex(UserError, "archived"):
            change.action_apply()
        change.action_unarchive()
        change.action_apply()
        self.assertEqual(change.state, "scheduled")
