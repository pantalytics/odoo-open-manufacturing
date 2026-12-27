# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from importlib import util

from odoo import SUPERUSER_ID
from odoo.addons.pan_plm.tests.common import PlmCommon
from odoo.tests import tagged
from odoo.tools import file_path


@tagged("post_install", "-at_install")
class TestMovedStep(PlmCommon):
    """A step belongs to an operation: it can move to another one, and it goes with it."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.cut, cls.drill = cls.bom.operation_ids
        cls.length = cls._step("Length", cls.cut)

    @classmethod
    def _step(cls, title, operation, **vals):
        return cls.env["pan.quality.point"].create(
            {
                "title": title,
                "operation_id": operation.id,
                "test_type": "instructions",
                **vals,
            }
        )

    def _places(self, bom):
        return {
            (operation.name, step.title)
            for operation in bom.operation_ids
            for step in operation.pan_point_ids
        }

    def _up_to_date(self, change, mine=()):
        """In the dialog: this change for these (name, field), the current version for the rest."""
        wizard = self.env["pan.plm.update.wizard"].browse(
            change.action_up_to_date()["res_id"]
        )
        for line in wizard.line_ids:
            own = (line.name, line.field_name) in mine
            line.use = "mine" if own else "theirs"
        wizard.with_user(self.engineer).action_confirm()
        self.assertFalse(change.has_conflict)

    def _polish(self):
        return self.env["mrp.routing.workcenter"].create(
            {"name": "Polish", "bom_id": self.bom.id, "workcenter_id": self.saw.id}
        )

    # -- a step that moved ----------------------------------------------------------------------

    def test_in_what_changed(self):
        self._role(self.new, self.approver)
        change = self._change()
        self._answer(change, self.approver)
        self.assertTrue(change.is_approved)
        new = change.new_bom_id
        step = new.operation_ids.pan_point_ids.with_user(self.engineer)
        step.operation_id = new.operation_ids[1]
        line = change.line_ids
        self.assertEqual(
            (line.kind, line.name, line.field_name, line.old_value, line.new_value),
            ("step", "Length", "operation_id", "Cut", "Drill"),
        )
        self.assertFalse(change.is_approved)
        step.operation_id = new.operation_ids[0]
        self.assertFalse(change.line_ids)

    def test_on_the_current_version(self):
        change, other = self._change(), self._change()
        self.length.operation_id = self.drill
        for one in (change, other):
            self.assertTrue(one.has_conflict)
            self.assertEqual(one.conflict_line_ids.field_name, "operation_id")
        self._up_to_date(change)
        self.assertFalse(change.line_ids)
        self.assertEqual(self._places(change.new_bom_id), {("Drill", "Length")})
        self._up_to_date(other, mine=[("Length", "operation_id")])
        self.assertEqual(self._places(other.new_bom_id), {("Cut", "Length")})
        self.assertEqual(
            self._rows(other.line_ids), {("step", "update", "Length", "operation_id")}
        )

    def test_to_an_operation_that_is_gone_here(self):
        """This change took Drill out: the step stays where it is, and the history says so."""
        change = self._change()
        change.new_bom_id.operation_ids[1].with_user(self.engineer).unlink()
        self.length.write({"operation_id": self.drill.id, "reason": "Saw is blunt"})
        self._up_to_date(change)
        step = change.new_bom_id.operation_ids.pan_point_ids
        self.assertEqual(step.operation_id.name, "Cut")
        self.assertIn("Saw is blunt", step.reason)
        said = str(change.message_ids[:3].mapped("body"))
        self.assertIn("Drill", said)
        self.assertNotIn("blunt", said)
        self.assertIn(
            ("step", "update", "Length", "operation_id"), self._rows(change.line_ids)
        )

    def test_to_a_new_operation(self):
        """The operation comes with its steps, and this one is there already."""
        for mine, place in (((), "Polish"), ([("Length", "operation_id")], "Cut")):
            change = self._change()
            polish = self._polish()
            self._step("Shine", polish)
            self.length.operation_id = polish
            self._up_to_date(change, mine)
            self.assertEqual(
                self._places(change.new_bom_id),
                {("Polish", "Shine"), (place, "Length")},
            )
            steps = change.new_bom_id.operation_ids.pan_point_ids
            self.assertEqual(len(steps), 2)
            change.action_cancel()
            self.length.operation_id = self.cut
            polish.unlink()

    # -- an operation that goes -----------------------------------------------------------------

    def test_an_operation_goes_with_its_steps(self):
        change = self._change()
        self.cut.unlink()
        self._up_to_date(change)
        self.assertFalse(change.line_ids)
        self.assertEqual(change.new_bom_id.operation_ids.mapped("name"), ["Drill"])

    def test_an_operation_that_was_archived(self):
        """The step went with it: it can go on its own too."""
        change, other = self._change(), self._change()
        self.cut.action_archive()
        self._up_to_date(change)
        self.assertFalse(change.line_ids)
        self._up_to_date(other, mine=[("Cut", "")])
        self.assertFalse(self._places(other.new_bom_id))
        self.assertEqual(self._rows(other.line_ids), {("operation", "add", "Cut", "")})

    def test_only_the_operation_goes(self):
        """The step cannot stay without it, so the history does not say that it did."""
        change = self._change()
        self.cut.unlink()
        self._up_to_date(change, mine=[("Length", "")])
        self.assertFalse(self._places(change.new_bom_id))
        self.assertNotIn("Length", str(change.message_ids.mapped("body")))

    def test_the_step_moved_and_the_operation_went(self):
        change = self._change()
        self.length.operation_id = self.drill
        self.cut.unlink()
        self._up_to_date(change)
        self.assertFalse(change.line_ids)
        self.assertEqual(self._places(change.new_bom_id), {("Drill", "Length")})

    # -- an update ------------------------------------------------------------------------------

    def _as_before(self, change):
        """As the version before this one left it: a base and a fingerprint without the operation."""
        base = change.base
        for one in base["step"].values():
            one["values"].pop("operation_id")
        old = "0" * 64
        self.env.flush_all()
        change.approval_ids.sudo().filtered("answer").fingerprint = old
        change.sudo().base = base
        self.env.flush_all()
        self.env.cr.execute(
            "UPDATE pan_plm_change SET fingerprint = %s WHERE id = %s",
            [old, change.id],
        )
        self.env.invalidate_all()

    def _migrate_steps(self):
        path = file_path("pan_plm_quality/migrations/19.0.1.6.0/end-migration.py")
        spec = util.spec_from_file_location("plm_quality_migration", path)
        module = util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.env.flush_all()
        module.migrate(self.env(user=SUPERUSER_ID).cr, "19.0.1.5.0")
        self.env.invalidate_all()

    def test_migration(self):
        self._role(self.new, self.approver)
        same, moved = self._change(), self._change()
        same.new_bom_id.bom_line_ids[0].product_qty = 5
        moved.new_bom_id.operation_ids.pan_point_ids.operation_id = (
            moved.new_bom_id.operation_ids[1]
        )
        for change in (same, moved):
            self._answer(change, self.approver)
            self._as_before(change)
            self.assertTrue(change.is_approved)
        # What the approver of this one never saw.
        moved.sudo().line_ids.unlink()
        for _again in range(2):
            self._migrate_steps()
            self.assertTrue(same.is_approved)
            self.assertFalse(same.has_conflict)
            self.assertFalse(moved.is_approved)
            self.assertEqual(moved.line_ids.field_name, "operation_id")
        self.length.operation_id = self.drill
        self.assertEqual(same.conflict_line_ids.old_value, "Cut")
        self.assertTrue(same.has_conflict)
