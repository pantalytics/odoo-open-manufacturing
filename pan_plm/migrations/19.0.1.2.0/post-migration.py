# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    """Design files are a part of a version from here on: open changes and replaced versions get those of now."""
    env = api.Environment(cr, SUPERUSER_ID, {})
    changes = env["pan.plm.change"].with_context(active_test=False)
    for change in changes.search([("state", "in", ("progress", "scheduled"))]):
        base = change.base or {}
        if "document" in base:
            continue
        counts = change.approval_ids.filtered(
            lambda a, now=change.fingerprint: a.answer and a.fingerprint == now
        )
        documents = change._current_documents()
        documents._pan_copy(change, company_id=change.company_id.id)
        Snapshot = env["pan.plm.snapshot"]
        change.base = {**base, "document": Snapshot._take_documents(documents)}
        # Nothing else than was approved: the approval keeps counting.
        counts.fingerprint = change.fingerprint
        change._ask_approvers()
    done = changes.search([("state", "=", "done"), ("new_bom_id", "!=", False)])
    for bom in done.bom_id.filtered(lambda b: not b.active):
        change = done.filtered(lambda c, bom=bom: c.bom_id == bom)[:1]
        if not bom._pan_documents():
            change._current_documents()._pan_copy(bom)
