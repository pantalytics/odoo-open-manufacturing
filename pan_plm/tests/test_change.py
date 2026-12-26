# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import PlmCommon


@tagged("post_install", "-at_install")
class TestChange(PlmCommon):
    def test_new_version(self):
        change = self._change()
        new = change.new_bom_id
        self.assertFalse(new.active)
        self.assertTrue(self.bom.active)
        self.assertEqual((self.bom.pan_version, new.pan_version), (1, 2))
        self.assertEqual(new.pan_previous_bom_id, self.bom)
        self.assertFalse(change.line_ids, "a copy is no change")
        found = self.env["mrp.bom"]._bom_find(self.table)
        self.assertEqual(found[self.table], self.bom)
        self.assertEqual(self._line(new, self.wood).operation_id, new.operation_ids[0])
        with self.assertRaises(UserError):
            change.action_start()

    def test_what_changed(self):
        change = self._change()
        new = change.new_bom_id
        self._line(new, self.wood).product_qty = 5
        self._line(new, self.screw).unlink()
        new.write(
            {"bom_line_ids": [(0, 0, {"product_id": self.glue.id, "product_qty": 1})]}
        )
        new.operation_ids[1].time_cycle_manual = 12.5
        self.assertEqual(
            self._rows(change.line_ids),
            {
                ("component", "update", "Wood", "product_qty"),
                ("component", "remove", "Screw", ""),
                ("component", "add", "Glue", ""),
                ("operation", "update", "Drill", "time_cycle_manual"),
            },
        )
        wood = change.line_ids.filtered(lambda x: x.name == "Wood")
        self.assertEqual(
            (wood.old_value, wood.new_value, wood.field_label), ("4", "5", "Quantity")
        )
        self._line(new, self.wood).product_qty = 4
        self.assertNotIn("Wood", change.line_ids.mapped("name"))

    def test_same_component_twice(self):
        """Told apart by what they were copied from, not by the product."""
        self.bom.write(
            {"bom_line_ids": [(0, 0, {"product_id": self.wood.id, "product_qty": 1})]}
        )
        change = self._change()
        self._line(change.new_bom_id, self.wood)[1].product_qty = 2
        self.assertEqual(
            change.line_ids.mapped(lambda x: (x.old_value, x.new_value)), [("1", "2")]
        )

    def test_operation_of_a_component(self):
        change = self._change()
        new = change.new_bom_id
        self._line(new, self.wood).operation_id = new.operation_ids[1]
        self.assertEqual(
            self._rows(change.line_ids),
            {("component", "update", "Wood", "operation_id")},
        )
        self.assertEqual(change.line_ids.new_value, "Drill")

    def test_archived_operation_is_removed(self):
        change = self._change()
        change.new_bom_id.operation_ids[1].action_archive()
        self.assertIn(("operation", "remove", "Drill", ""), self._rows(change.line_ids))

    def test_original_line_is_gone(self):
        """The copy still knows what it was."""
        change = self._change()
        self._line(self.bom, self.screw).unlink()
        self.assertFalse(change.line_ids)
        self.assertEqual(
            self._rows(change.conflict_line_ids),
            {("component", "remove", "Screw", "")},
        )

    def test_product_only(self):
        change = self._change(start=False, apply_on="product", bom_id=False)
        change.action_start()
        self.assertFalse(change.new_bom_id)
        change.stage_id = self.ready
        change.action_apply()
        self.assertEqual(self.table.product_tmpl_id.pan_version, 2)
        self.assertEqual((change.state, change.version), ("done", 2))

    def test_versions_are_only_made_here(self):
        with self.assertRaises(UserError):
            self.bom.with_user(self.manager).pan_version = 7
        change = self._change()
        new = change.new_bom_id.with_user(self.manager)
        for vals in (
            {"active": True},
            {"product_tmpl_id": self.wood.product_tmpl_id.id},
        ):
            with self.assertRaises(UserError):
                new.write(vals)
        with self.assertRaises(UserError):
            new.action_unarchive()

    def test_from_a_manufacturing_order(self):
        order = self.env["mrp.production"].create({"product_id": self.table.id})
        context = order.action_pan_change()["context"]
        change = (
            self.env["pan.plm.change"]
            .with_context(**context)
            .create({"name": "x", "type_id": self.type.id})
        )
        self.assertEqual((change.bom_id, change.production_id), (self.bom, order))

    def test_cancel_and_reopen(self):
        change = self._change()
        change.action_cancel()
        with self.assertRaises(UserError):
            change.action_apply()
        change.action_reopen()
        self.assertEqual(change.state, "progress")
        with self.assertRaises(UserError):
            change.sudo(False).with_user(self.env.ref("base.user_admin")).unlink()
