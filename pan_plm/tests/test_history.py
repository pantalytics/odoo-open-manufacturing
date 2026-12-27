# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from datetime import timedelta

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import PlmCommon


@tagged("post_install", "-at_install")
class TestHistory(PlmCommon):
    def _history(self, bom):
        """What the button opens is what it counts."""
        bom.invalidate_recordset()
        bom = bom.with_user(self.engineer)
        action = bom.action_pan_changes()
        found = self.env["pan.plm.change"].with_user(self.engineer)
        found = found.search(action["domain"])
        self.assertEqual(bom.pan_change_count, len(found))
        return found, action

    def test_every_version_shows_all(self):
        other = self.bom.copy()
        self._change(bom_id=other.id)
        self.assertFalse(self._history(self.bom)[0])
        first = self._change()
        self._apply(first)
        second = self._change(bom_id=first.new_bom_id.id)
        self._apply(second)
        coming = self._change(bom_id=second.new_bom_id.id)
        idea = self._change(start=False, bom_id=second.new_bom_id.id)
        versions = (self.bom, first.new_bom_id, second.new_bom_id, coming.new_bom_id)
        for bom in versions:
            found, action = self._history(bom)
            self.assertEqual(found, first | second | coming | idea)
            self.assertEqual(action["context"]["default_bom_id"], second.new_bom_id.id)
        first = first.with_user(self.engineer)
        self.assertEqual(first.applied_user_id, self.engineer)
        self.assertEqual(first.user_id, self.engineer)
        self.assertTrue(first.done_date)

    def test_no_zero_after_it_was_applied(self):
        change = self._change()
        self._apply(change)
        for bom in (self.bom, change.new_bom_id):
            self.assertEqual(self._history(bom)[0], change)

    def test_applied_by_somebody_else(self):
        change = self._change()
        change.stage_id = self.ready
        change.with_user(self.approver).action_apply()
        self.assertEqual(change.applied_user_id, self.approver)
        with self.assertRaises(UserError):
            change.applied_user_id = self.engineer

    def test_applied_at_its_date_by_who_planned_it(self):
        now = fields.Datetime.now()
        change = self._change(
            effectivity="date", effectivity_date=now + timedelta(days=1)
        )
        change.stage_id = self.ready
        change.with_user(self.approver).action_apply()
        self.assertEqual(change.state, "scheduled")
        change.effectivity_date = now + timedelta(days=2)
        self.assertEqual(change.state, "progress")
        self.assertFalse(change.applied_user_id, "it has to be planned again")
        change.with_user(self.approver).action_apply()
        change.sudo().effectivity_date = now - timedelta(days=1)
        self.env["pan.plm.change"].sudo()._cron_apply()
        self.assertEqual(change.state, "done")
        self.assertEqual(change.applied_user_id, self.approver)


@tagged("post_install", "-at_install")
class TestApprovalState(PlmCommon):
    def _found(self, *states):
        Change = self.env["pan.plm.change"].with_user(self.engineer)
        mine = ("type_id", "=", self.type.id)
        return Change.search([mine, ("approval_state", "in", states)])

    def test_state(self):
        self._role(self.review, self.approver)
        self._role(self.review, self.manager, name="Extra", is_required=False)
        rest, change = self._change(start=False), self._change()
        self.assertFalse(change.approval_state, "nobody has to approve here")
        change.stage_id = self.review
        self.assertEqual(change.approval_state, "open")
        self._answer(change, self.approver, "reject")
        self.assertEqual(change.approval_state, "rejected")
        self.assertEqual(self._found("rejected"), change)
        self.assertFalse(self._found("approved", "open"))
        self.assertEqual(self._found(False), rest)
        # It stays with who rejected it, and with everybody in the overview.
        self.env.invalidate_all()
        kind = self.type.with_user(self.approver)
        self.assertEqual((kind.my_approval_count, kind.approval_count), (1, 1))
        self.assertFalse(
            change.activity_ids.filtered(lambda a: a.user_id == self.approver)
        )
        # Also when somebody moves it back to work on it.
        change.stage_id = self.new
        self.assertEqual(change.approval_state, "rejected")
        change.stage_id = self.review
        self._line(change.new_bom_id, self.wood).product_qty = 5
        self.assertEqual(change.approval_state, "open", "changed: asked again")
        self._answer(change, self.approver)
        self.assertEqual(change.approval_state, "approved")
        self.assertEqual(self._found("approved"), change)
        Change = self.env["pan.plm.change"]
        self.assertNotIn(change, Change.search([("approval_state", "!=", "approved")]))
        self.assertIn(rest, Change.search([("approval_state", "!=", "approved")]))
        change.stage_id = self.ready
        change.action_apply()
        self.assertFalse(change.approval_state)
