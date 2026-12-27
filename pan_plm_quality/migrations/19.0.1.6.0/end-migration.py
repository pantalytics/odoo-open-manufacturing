# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    """The operation of a step counts from here on. Where a change started from is taken from the current version: nobody
    wrote it down. A change where that makes no difference keeps its approvals."""
    env = api.Environment(cr, SUPERUSER_ID, {})
    changes = env["pan.plm.change"].with_context(active_test=False)
    for change in changes.search([("state", "in", ("progress", "scheduled"))]):
        base = change.base or {}
        now = change._take_current(base).get("step", {})
        steps = {
            key: {
                **one,
                "values": {
                    "operation_id": now[key]["values"]["operation_id"],
                    **one["values"],
                },
            }
            for key, one in base.get("step", {}).items()
            if key in now
        }
        rows = _rows(change)
        counts = change.approval_ids.filtered(
            lambda a, seen=change.fingerprint: a.answer and a.fingerprint == seen
        )
        if steps:
            change.base = {**base, "step": {**base["step"], **steps}}
        # Also when nothing is filled in: what the new version is was worked out without it.
        change.modified(["base"])
        if _rows(change) == rows:
            counts.fingerprint = change.fingerprint
        change._ask_approvers()


def _rows(change):
    """What an approver saw."""
    return {
        (x.side, x.kind, x.action, x.name, x.field_name)
        for x in change.line_ids | change.conflict_line_ids
    }
