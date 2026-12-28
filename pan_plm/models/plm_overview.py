# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models


class PanPlmChange(models.Model):
    """What waits for whom: worked out in one place, for the overview, the filters and the form alike."""

    _inherit = "pan.plm.change"

    waits_for_me = fields.Boolean(
        "My Approvals", compute="_compute_waits", search="_search_waits_for_me"
    )
    waits_for_approval = fields.Boolean(
        "All Approvals", compute="_compute_waits", search="_search_waits_for_approval"
    )
    is_ready = fields.Boolean(
        "To Apply", compute="_compute_waits", search="_search_is_ready"
    )
    approval_state = fields.Selection(
        [("open", "To Approve"), ("approved", "Approved"), ("rejected", "Rejected")],
        "Approval",
        compute="_compute_approval_state",
        search="_search_approval_state",
    )

    @api.depends("state", "stage_id", "has_conflict", "approval_ids.state")
    @api.depends_context("uid")
    def _compute_waits(self):
        for change in self:
            asked = change._asked()
            change.waits_for_me = self.env.user in asked
            change.waits_for_approval = bool(asked)
            change.is_ready = change._is_ready()

    @api.depends("state", "stage_id", "approval_ids.state", "approval_ids.is_required")
    def _compute_approval_state(self):
        """Of what has to be approved to go on. A rejected change is rejected in every stage, until it is changed or
        approved."""
        for change in self:
            state, seen = False, change.sudo()
            required = seen.approval_ids.filtered("is_required").mapped("state")
            if change.state in ("progress", "scheduled"):
                if "rejected" in required:
                    state = "rejected"
                elif seen._missing_roles():
                    state = "open"
                elif "approved" in required:
                    state = "approved"
            change.approval_state = state

    def _asked(self):
        """Whose answer is waited for. Who rejected it can still approve it: it stays with them until it is changed."""
        change = self.sudo()
        waits = change._waiting()
        if change.active and change.state in ("progress", "scheduled"):
            waits |= change.approval_ids.filtered(lambda a: a.state == "rejected")
        return self.env["res.users"].union(*map(change._approvers, waits.role_id))

    def _is_ready(self):
        return bool(
            self.state == "progress"
            and self.stage_id.allow_apply
            and not self.has_conflict
            and self.is_approved
        )

    @api.model
    def _open_ids(self, wanted, operator, value):
        """The open changes this holds for. There are never many: the rest is applied or cancelled."""
        if operator not in ("in", "not in"):
            return NotImplemented
        changes = self.search([("state", "in", ("progress", "scheduled"))])
        return [("id", operator, changes.filtered(wanted).ids)]

    def _search_approval_state(self, operator, value):
        if operator != "in":
            return NotImplemented
        changes = self.search([("state", "in", ("progress", "scheduled"))])
        found = changes.filtered(lambda c: c.approval_state in value)
        if False in value:
            named = changes.filtered("approval_state")
            return ["|", ("id", "in", found.ids), ("id", "not in", named.ids)]
        return [("id", "in", found.ids)]

    def _search_waits_for_me(self, operator, value):
        me = self.env.user
        return self._open_ids(lambda c: me in c._asked(), operator, value)

    def _search_waits_for_approval(self, operator, value):
        return self._open_ids(lambda c: c._asked(), operator, value)

    def _search_is_ready(self, operator, value):
        return self._open_ids(lambda c: c._is_ready(), operator, value)


class PanPlmType(models.Model):
    _inherit = "pan.plm.type"

    my_approval_count = fields.Integer("My Approvals", compute="_compute_waiting_count")
    approval_count = fields.Integer("All Approvals", compute="_compute_waiting_count")
    ready_count = fields.Integer("To Apply", compute="_compute_waiting_count")

    @api.depends_context("uid")
    def _compute_waiting_count(self):
        changes = self.env["pan.plm.change"].search(
            [("type_id", "in", self.ids), ("state", "in", ("progress", "scheduled"))]
        )
        for kind in self:
            mine = changes.filtered(lambda c, kind=kind: c.type_id == kind)
            kind.my_approval_count = len(mine.filtered("waits_for_me"))
            kind.approval_count = len(mine.filtered("waits_for_approval"))
            kind.ready_count = len(mine.filtered("is_ready"))
