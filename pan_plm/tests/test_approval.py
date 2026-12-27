# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import PlmCommon


@tagged("post_install", "-at_install")
class TestApproval(PlmCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.role = cls._role(cls.review, cls.approver)

    def test_not_further_without(self):
        change = self._change()
        change.stage_id = self.review
        self.assertEqual(change.approval_ids.state, "open")
        for stage in (self.ready, self.final):
            with self.assertRaises(UserError):
                change.stage_id = stage
        with self.assertRaisesRegex(UserError, "plm-approver"):
            change.write({"stage_id": self.ready.id})
        self._answer(change, self.approver)
        change.stage_id = self.ready
        self.assertEqual(change.stage_id, self.ready)

    def test_not_over_a_stage(self):
        """From New to Ready at once: Review has an approver."""
        change = self._change()
        with self.assertRaisesRegex(UserError, "approval of"):
            change.stage_id = self.ready

    def test_not_created_further(self):
        with self.assertRaises(UserError):
            self._change(start=False, stage_id=self.ready.id)

    def test_changed_after_the_approval(self):
        change = self._change()
        change.stage_id = self.review
        self._answer(change, self.approver)
        change.stage_id = self.ready
        line = self._line(change.new_bom_id, self.wood).with_user(self.engineer)
        line.product_qty = 6
        self.assertEqual(change.approval_ids.state, "outdated")
        with self.assertRaisesRegex(UserError, "approval of"):
            change.action_apply()
        line.product_qty = 4
        self.assertEqual(change.approval_ids.state, "approved", "that was approved")
        line.product_qty = 6
        self._answer(change, self.approver)
        change.action_apply()
        self.assertEqual(change.state, "done")

    def test_old_screen(self):
        change = self._change()
        change.stage_id = self.review
        screen = change.with_user(self.approver).with_context(
            pan_seen=change.fingerprint
        )
        self._line(change.new_bom_id, self.wood).product_qty = 6
        with self.assertRaisesRegex(UserError, "changed since"):
            screen.action_approve()
        with self.assertRaises(UserError):
            screen.with_context(pan_seen=None).action_approve()
        self.assertEqual(change.approval_ids.state, "open")

    def test_reject(self):
        change = self._change()
        change.stage_id = self.review
        self._answer(change, self.approver, "reject")
        self.assertEqual(change.approval_ids.state, "rejected")
        with self.assertRaises(UserError):
            change.stage_id = self.ready
        self._answer(change, self.approver)
        change.stage_id = self.ready

    def test_optional(self):
        self.role.is_required = False
        change = self._change()
        change.stage_id = self.review
        change.stage_id = self.ready

    def test_somebody_else(self):
        change = self._change()
        change.stage_id = self.review
        with self.assertRaisesRegex(UserError, "not an approver"):
            self._answer(change, self.engineer)

    def test_not_over_rpc(self):
        change = self._change()
        change.stage_id = self.review
        for vals in (
            {"state": "done"},
            {"fingerprint": "x"},
            {"approval_ids": [(5, 0, 0)]},
            {"new_bom_id": self.bom.id},
            {"line_ids": [(5, 0, 0)]},
            {"base": {}},
        ):
            with self.assertRaises(UserError):
                change.write(vals)
        with self.assertRaises(UserError):
            change.approval_ids.write({"answer": "approved"})
        with self.assertRaises(UserError):
            self.role.with_user(self.engineer).user_ids = self.engineer
        with self.assertRaises(UserError):
            change.action_apply()

    def test_approver_is_told(self):
        change = self._change()
        change.stage_id = self.review
        self.assertEqual(change.activity_ids.user_id, self.approver)
        self._answer(change, self.approver)
        self.assertFalse(change.activity_ids)
        self._line(change.new_bom_id, self.wood).product_qty = 6
        self.env["pan.plm.change"]._cron_apply()
        self.assertEqual(change.activity_ids.user_id, self.approver, "asked again")
        change.action_cancel()
        self.assertFalse(change.activity_ids)

    def test_role_added_later(self):
        change = self._change()
        change.stage_id = self.review
        self._answer(change, self.approver)
        self._role(self.review, self.engineer, name="Quality")
        with self.assertRaisesRegex(UserError, "Quality"):
            change.stage_id = self.ready
        self._answer(change, self.engineer)
        change.stage_id = self.ready

    def test_own_change(self):
        self.role.user_ids = self.engineer | self.approver
        change = self._change()
        change.stage_id = self.review
        self.assertTrue(change.can_approve, "by default")
        self.review.allow_own_approval = False
        change.invalidate_recordset()
        self.assertFalse(change.can_approve)
        with self.assertRaisesRegex(UserError, "not an approver"):
            self._answer(change, self.engineer)
        change._ask_approvers()
        self.assertEqual(change.activity_ids.user_id, self.approver)
        with self.assertRaisesRegex(UserError, "approval of"):
            change.stage_id = self.ready
        self._answer(change, self.approver)
        change.stage_id = self.ready

    def test_asked_again_at_once(self):
        change = self._change()
        self.assertFalse(change.no_approvers)
        change.stage_id = self.review
        self._answer(change, self.approver)
        self.assertFalse(change.activity_ids)
        self.assertFalse(change.has_lapsed)
        self._line(change.new_bom_id, self.wood).product_qty = 7
        self.assertTrue(change.has_lapsed)
        self.assertEqual(change.activity_ids.user_id, self.approver)

    def test_the_name_of_the_version_is_approved_too(self):
        change = self._change()
        change.stage_id = self.review
        self._answer(change, self.approver)
        change.new_bom_id.code = "Other"
        self.assertEqual(change.approval_ids.state, "outdated")
        self.assertEqual(change.line_ids.field_name, "code")

    def test_nobody_approves(self):
        self.role.unlink()
        self.assertTrue(self._change().no_approvers)

    def _other_type(self):
        """With the same first stage, and none of the others."""
        other = self.env["pan.plm.type"].create({"name": "Small"})
        self.new.type_ids += other
        return other

    def test_another_type(self):
        """The approvers of the type it was are asked nothing."""
        first = self._role(self.new, self.approver, name="First")
        change = self._change(start=False)
        self.assertEqual(change.approval_ids.role_id, first)
        other = self.env["pan.plm.type"].create({"name": "Small"})
        self.env["pan.plm.stage"].create(
            {"name": "Small", "sequence": -200, "type_ids": other.ids}
        )
        change.type_id = other
        change.action_start()
        self.assertFalse(change.approval_ids)
        self.assertFalse(change.activity_ids)
        self.assertFalse(change.waits_for_approval)

    def test_another_type_with_the_same_stage(self):
        other = self._other_type()
        self._role(self.new, self.approver, name="First")
        small = self.env["pan.plm.stage"].create(
            {"name": "Before", "sequence": -200, "type_ids": other.ids}
        )
        role = self._role(small, self.approver, name="Before")
        change = self._change(start=False)
        change.type_id = other
        self.assertEqual(change.stage_id, self.new)
        self.assertEqual(change.approval_ids.role_id, (role | self.new.role_ids))

    def test_back_to_an_earlier_stage(self):
        """Who approves a stage it is not in any more waits until it is there again."""
        change = self._change()
        change.stage_id = self.review
        self.assertEqual(change.activity_ids.user_id, self.approver)
        change.stage_id = self.new
        self.assertFalse(change.activity_ids)
        self.assertFalse(change.waits_for_approval)
        change.stage_id = self.review
        self._answer(change, self.approver)
        change.stage_id = self.new
        self._line(change.new_bom_id, self.wood).product_qty = 6
        self.assertFalse(change.activity_ids)
        self.assertEqual(change.approval_ids.state, "outdated", "it stays in the list")
        change.stage_id = self.review
        self.assertEqual(change.activity_ids.user_id, self.approver)

    def test_one_answered_and_one_not(self):
        """Read at once, right after something changed: as the planned action does."""
        self._role(self.new, self.manager, name="First")
        self._role(self.new, self.approver, name="Second")
        change = self._change()
        self._answer(change, self.approver)
        self.assertEqual(change.approval_ids.mapped("state"), ["open", "approved"])
        self._line(change.new_bom_id, self.wood).product_qty = 5
        self._answer(change, self.approver)
        self.env.flush_all()
        approvals = change.sudo().approval_ids
        # What changed is still to be written: that empties what is known of everything else.
        change.sudo().state = "scheduled"
        self.assertEqual(approvals.mapped("state"), ["open", "approved"])

    def test_archived(self):
        change = self._change()
        change.stage_id = self.review
        change.action_archive()
        self.assertFalse(change.activity_ids)
        change.action_unarchive()
        self.assertEqual(change.activity_ids.user_id, self.approver)
