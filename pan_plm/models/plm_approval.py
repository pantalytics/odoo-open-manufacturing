# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models
from odoo.exceptions import UserError


class PanPlmApproval(models.Model):
    """What somebody said about a change, and about which version of it."""

    _name = "pan.plm.approval"
    _description = "Engineering Change Approval"
    _order = "stage_sequence, role_sequence, id"

    change_id = fields.Many2one(
        "pan.plm.change", required=True, index=True, ondelete="cascade", readonly=True
    )
    role_id = fields.Many2one(
        "pan.plm.role", "Role", required=True, readonly=True, ondelete="cascade"
    )
    stage_id = fields.Many2one(related="role_id.stage_id", store=True)
    stage_sequence = fields.Integer(
        "Stage Order", related="stage_id.sequence", store=True
    )
    role_sequence = fields.Integer("Role Order", related="role_id.sequence", store=True)
    is_required = fields.Boolean(related="role_id.is_required")
    allowed_user_ids = fields.Many2many(related="role_id.user_ids", string="By")
    answer = fields.Selection(
        [("approved", "Approved"), ("rejected", "Rejected")], readonly=True
    )
    state = fields.Selection(
        [
            ("open", "To Approve"),
            ("approved", "Approved"),
            ("rejected", "Rejected"),
            ("outdated", "Changed Since"),
        ],
        "Status",
        compute="_compute_state",
    )
    user_id = fields.Many2one("res.users", "Answered By", readonly=True)
    date = fields.Datetime("Answered On", readonly=True)
    fingerprint = fields.Char(readonly=True)

    _once = models.Constraint(
        "unique (change_id, role_id)", "One approval per role and change."
    )

    @api.depends("answer", "fingerprint", "change_id.fingerprint")
    def _compute_state(self):
        # First: what is still to be computed of one change would empty what was set for another.
        self.change_id.mapped("fingerprint")
        for approval in self:
            if not approval.answer:
                approval.state = "open"
            elif approval.fingerprint != approval.change_id.fingerprint:
                approval.state = "outdated"
            else:
                approval.state = approval.answer


class PanPlmChange(models.Model):
    _inherit = "pan.plm.change"

    has_lapsed = fields.Boolean(compute="_compute_approval_text")
    no_approvers = fields.Boolean(compute="_compute_approval_text")

    @api.depends("approval_ids.state", "approval_ids.is_required", "stage_id")
    @api.depends_context("uid")
    def _compute_is_approved(self):
        for change in self:
            change.is_approved = not change._missing_roles()
            change.can_approve = change.state in ("progress", "scheduled") and any(
                self.env.user in change._approvers(r) for r in change._roles()
            )

    @api.depends("state", "type_id", "approval_ids.state", "approval_ids.is_required")
    def _compute_approval_text(self):
        for change in self:
            approvals = change.sudo().approval_ids.filtered("is_required")
            change.has_lapsed = change.state in ("progress", "scheduled") and any(
                approval.state == "outdated" for approval in approvals
            )
            stages = change.sudo()._stages()
            change.no_approvers = not stages.role_ids.filtered("is_required")

    def _approvers(self, role):
        """Who can say yes for a role."""
        users = role.sudo().user_ids
        if role.sudo().stage_id.allow_own_approval:
            return users
        return users - self.user_id - self.create_uid

    def _roles(self):
        """Of the stage it is in and of those before it."""
        stages = self._stages()
        here = stages.ids.index(self.stage_id.id) if self.stage_id in stages else 0
        return stages[: here + 1].role_ids

    def _missing_roles(self, until=None):
        """The roles that still have to approve before it leaves its stage; with `until`, before it gets there."""
        self.ensure_one()
        stages = self._stages()
        order = {stage: n for n, stage in enumerate(stages)}
        last = (
            order.get(until, len(order)) if until else order.get(self.stage_id, 0) + 1
        )
        roles = stages[:last].role_ids.filtered("is_required")
        approved = self.approval_ids.filtered(lambda a: a.state == "approved").role_id
        return roles - approved

    def _check_approved(self, until=None):
        self.ensure_one()
        missing = self.sudo()._missing_roles(until)
        if missing:
            raise UserError(
                self.env._(
                    "%(change)s still needs the approval of: %(roles)s",
                    change=self.display_name,
                    roles=", ".join(
                        f"{role.name} ({', '.join(self._approvers(role).mapped('name'))})"
                        for role in missing
                    ),
                )
            )

    def _enter_stage(self):
        """The approvals of the stage it is in and of those before it, and somebody who knows about it. What nobody
        answered goes again when it does not go through that stage, or went back from it."""
        for change in self.sudo():
            if change.state in ("done", "cancel"):
                continue
            roles = change._roles()
            change.approval_ids.filtered(
                lambda a, roles=roles: not a.answer and a.role_id not in roles
            ).unlink()
            for role in roles - change.approval_ids.role_id:
                self.env["pan.plm.approval"].sudo().create(
                    {"change_id": change.id, "role_id": role.id}
                )
            change._ask_approvers()

    def _waiting(self):
        """The approvals it waits for, of the stages it got to."""
        self.ensure_one()
        change = self.sudo()
        if change.state not in ("progress", "scheduled") or not change.active:
            return change.approval_ids.browse()
        roles = change._roles()
        return change.approval_ids.filtered(
            lambda a: a.state in ("open", "outdated") and a.role_id in roles
        )

    def _ask_approvers(self):
        """An activity for everybody whose answer is waited for, and for nobody else."""
        kind = self.env.ref("pan_plm.activity_approve", raise_if_not_found=False)
        for change in self.sudo() if kind else ():
            there = change.activity_ids.filtered(lambda a: a.activity_type_id == kind)
            roles = change._waiting().role_id
            users = self.env["res.users"].union(*map(change._approvers, roles))
            there.filtered(lambda a, users=users: a.user_id not in users).unlink()
            for user in users - there.exists().user_id:
                change.activity_schedule("pan_plm.activity_approve", user_id=user.id)

    def action_start(self):
        result = super().action_start()
        self._enter_stage()
        return result

    def action_approve(self):
        return self._answer("approved")

    def action_reject(self):
        return self._answer("rejected")

    def _answer(self, answer):
        """For the roles this user has. The screen sends what it showed: approving is for that and nothing else."""
        self.ensure_one()
        seen = self.env.context.get("pan_seen")
        self._take_row()
        self._refuse_unless("progress", "scheduled")
        self._enter_stage()  # a role that was added since
        approvals = self.approval_ids.sudo().filtered(
            lambda a: self.env.user in self._approvers(a.role_id)
        )
        if not approvals:
            raise UserError(self.env._("You are not an approver of this change."))
        if seen != self.fingerprint:
            raise UserError(
                self.env._("It was changed since you opened it. Look at it again.")
            )
        approvals.write(
            {
                "answer": answer,
                "user_id": self.env.uid,
                "date": fields.Datetime.now(),
                "fingerprint": self.fingerprint,
            }
        )
        self._ask_approvers()
        if answer == "rejected" and self.state == "scheduled":
            self.sudo().state = "progress"
        roles = ", ".join(approvals.role_id.mapped("name"))
        self.message_post(
            body=self.env._("Approved: %s", roles)
            if answer == "approved"
            else self.env._("Rejected: %s", roles)
        )
        return True
