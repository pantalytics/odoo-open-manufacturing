# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    """At the end: what other modules add to an operation is a part of a version too. An update that stopped halfway never
    got here, and people worked with the database since: what has it already stays as it is."""
    env = api.Environment(cr, SUPERUSER_ID, {})
    since = _since(cr)
    _files(cr, since)
    env.invalidate_all()
    _open_changes(env, since)
    _applied_by(env)


def _since(cr):
    """When this database first had files of a bill of materials itself."""
    cr.execute(
        """
        SELECT create_date FROM ir_model_data
        WHERE module = 'pan_plm' AND name = 'field_product_document__pan_of_product'
        """
    )
    return cr.fetchone()[0]


def _files(cr, since):
    """Until here every copy was of a file of the product. What was added in an open change is of its bill of materials."""
    cr.execute(
        """
        UPDATE product_document d SET pan_of_product = true FROM ir_attachment a
        WHERE a.id = d.ir_attachment_id AND a.res_model IN ('pan.plm.change', 'mrp.bom')
        AND d.pan_origin_ref > 0 AND d.create_date < %s
        """,
        [since],
    )
    # A file that was attached in the messages of a new version was hidden, and stayed so when it was applied.
    cr.execute(
        """
        UPDATE product_document d SET attached_on_mrp = 'bom'
        FROM ir_attachment a, product_document here, ir_attachment b, pan_plm_change c
        WHERE a.id = d.ir_attachment_id AND d.attached_on_mrp = 'hidden'
        AND here.pan_change_id = c.id AND here.attached_on_mrp = 'hidden'
        AND b.id = here.ir_attachment_id AND c.state = 'done'
        AND a.res_model = 'product.template' AND a.res_id = c.product_tmpl_id
        AND a.name = b.name AND a.checksum = b.checksum
        """
    )
    cr.execute(
        """
        UPDATE product_document SET attached_on_mrp = 'bom'
        WHERE pan_change_id IS NOT NULL AND attached_on_mrp = 'hidden'
        """
    )


def _rows(change):
    """What an approver saw."""
    return {(x.kind, x.action, x.name, x.field_name) for x in change.line_ids}


def _exactly_zero(change, base, *versions):
    """Quality wrote the limits of a measure that was 0 to 0 in both versions, as that means no limits now."""
    limits = ("tolerance_min", "tolerance_max")
    for version in versions:
        for key, one in version.get("step", {}).items():
            was = base.get("step", {}).get(key, one)["values"]
            now = one["values"]
            both = {**now, **was}
            if (
                both["test_type"][0] == now["test_type"][0] == "measure"
                and not any(both[name][0] for name in ("norm", *limits))
                and [now[name][0] for name in limits] == [-0.000001, 0.000001]
            ):
                was.update({name: now[name] for name in limits})


def _open_changes(env, since):
    """What counts from here on: the files of the bill of materials itself, and fields of other modules. A change where
    that makes no difference keeps its approvals."""
    changes = env["pan.plm.change"].with_context(active_test=False)
    changes = changes.search([("state", "in", ("progress", "scheduled"))])
    before = {
        change: (
            _rows(change),
            change.approval_ids.filtered(
                lambda a, now=change.fingerprint: a.answer and a.fingerprint == now
            ),
        )
        for change in changes
    }
    added = env["product.document"]._pan_adopt()
    for change, (rows, counts) in before.items():
        files = change._current_documents() & added
        files._pan_copy(change, company_id=change.company_id.id)
        base = {kind: dict(ones) for kind, ones in (change.base or {}).items()}
        if files:
            taken = env["pan.plm.snapshot"]._take_documents(files)
            base["document"] = {**base.get("document", {}), **taken}
        now = change._take_current(base)
        for kind, ones in base.items():
            for key, one in ones.items():
                values = now.get(kind, {}).get(key, one)["values"]
                ones[key] = {**one, "values": {**values, **one["values"]}}
        if not change.new_bom_id or change.new_bom_id.create_date < since:
            _exactly_zero(change, base, now, change._take_new(base))
        change.base = base
        # Also when it is the same: what it is compared with was counted wrong.
        change.modified(["base"])
        if _rows(change) == rows:
            counts.fingerprint = change.fingerprint
        change._ask_approvers()


def _applied_by(env):
    """Who wrote Applied in the messages, and for one that was planned who planned it."""
    field = env["ir.model.fields"]._get("pan.plm.change", "state")
    planned = field.selection_ids.filtered(lambda s: s.value == "scheduled")
    env.cr.execute(
        """
        SELECT label.value FROM ir_model_fields_selection s, jsonb_each_text(s.name) label
        WHERE s.id = %s
        """,
        [planned.id],
    )
    labels = {label for (label,) in env.cr.fetchall()}
    done = env["pan.plm.change"].with_context(active_test=False)
    for change in done.search(
        [("state", "=", "done"), ("applied_user_id", "=", False)]
    ):
        env.cr.execute(
            """
            SELECT m.create_uid, v.new_value_char FROM mail_message m
            JOIN mail_tracking_value v ON v.mail_message_id = m.id
            WHERE m.model = 'pan.plm.change' AND m.res_id = %s AND v.field_id = %s
            ORDER BY m.id DESC LIMIT 2
            """,
            [change.id, field.id],
        )
        rows = env.cr.fetchall()
        if not rows:
            continue
        user = rows[0][0]
        if user == SUPERUSER_ID and len(rows) > 1 and rows[1][1] in labels:
            user = rows[1][0]
        change.applied_user_id = user
